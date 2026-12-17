"""Observed learning and transfer, kept separate from the automated proxy."""

from datetime import datetime
from pathlib import Path
import json
import math
import random
import statistics

import chess
import chess.svg

from . import fixtures, guide
from .baselines import baseline
from .records import environment, freeze_manifest, interval, read_sealed, seal, write_json
from .runtime import Interpreter

CONDITIONS = ("constitution", "principles", "unaided")
PHASES = ("first_use", "practiced", "retention")


def prepare(policy, out, participants=18):
    if not 9 <= participants <= 297 or participants % 9:
        raise ValueError("participants must be a multiple of nine, from 9 to 297, to balance conditions and block order")
    out = Path(out)
    # Use one colour from each constructed task cluster, never repeat a board
    # across phases, and exclude all worked examples. These tasks diagnose
    # recognition/transfer; human game benefit needs the separate game records.
    taught = {chess.Board(e["fen"]).epd() for e in guide.EXAMPLES}
    bank = [t for t in fixtures.tasks("test") if t["id"].endswith("white") and chess.Board(t["fen"]).epd() not in taught]
    random.Random(1300).shuffle(bank)
    blocks = [bank[i::3] for i in range(3)]
    manifest = freeze_manifest(out, {"kind": "learning-study-1.6", "environment": environment(),
        "policy": policy.model_dump(), "participants": participants, "seed": 1300,
        "conditions": CONDITIONS, "phases": PHASES, "assessment_blocks": [[t["id"] for t in b] for b in blocks],
        "training_minutes": 60, "retention_minimum_days": 7,
        "note": "Constructed transfer pilot; not representative human games or a powered efficacy study."})
    guide.build(policy, out / "materials" / "constitution")
    guide.build(baseline("principles"), out / "materials" / "principles")
    assignments = [(condition, rotation) for rotation in range(3) for condition in CONDITIONS]
    assignments = [assignments[i % 9] for i in range(participants)]
    random.Random(1300).shuffle(assignments)
    roster, keys, decisions = [], {}, {}
    for i, (condition, rotation) in enumerate(assignments, 1):
        participant = f"P{i:03d}"
        folder = out / "participants" / participant
        folder.mkdir(parents=True, exist_ok=True)
        tasks = []
        for phase_index, phase in enumerate(PHASES):
            for task in blocks[(phase_index + rotation) % 3]:
                task_id = task["id"]
                board = chess.Board(task["fen"])
                image = f"{task_id}.svg"
                (folder / image).write_text(chess.svg.board(board, size=420))
                tasks.append({"id": task_id, "phase": phase, "fen": task["fen"], "board": image,
                              "instruction": "Choose the move you would play. Use your assigned materials only."})
                key = f"{participant}:{phase}:{task_id}"
                cache_key = (condition, task_id)
                if cache_key not in decisions:
                    decisions[cache_key] = Interpreter(policy if condition == "constitution" else baseline("principles")).decide(board).to_dict() if condition != "unaided" else None
                decision = decisions[cache_key]
                keys[key] = {"acceptable": task["acceptable"], "kind": task["kind"], "cluster": task["cluster"], "decision": decision}
        roster.append({"id": participant, "condition": condition, "rotation": rotation, "tasks": tasks})
        write_json(folder / "packet.json", {"participant": participant, "condition": condition, "tasks": tasks,
                   "materials": None if condition == "unaided" else f"../../materials/{condition}/guide.md"})
        lines = [f"# Participant {participant}", "", f"Assigned condition: {condition}.", "",
                 "Work only on the phase released by the facilitator. Choose one legal move per board and explain the rule or idea you used. "
                 "Do not open the private directory or other participants' packets.", ""]
        for phase in PHASES:
            lines += [f"## {phase.replace('_', ' ').title()}", ""]
            for t in tasks:
                if t["phase"] == phase: lines += [f"### {t['id']}", "", f"![Position]({t['board']})", "", t["instruction"], ""]
        (folder / "packet.md").write_text("\n".join(lines))
    private = {"fingerprint": manifest["fingerprint"], "roster": roster, "keys": keys}
    write_json(out / "private" / "answer-key.json", seal(private))
    template = {"kind": "placeholder", "study_fingerprint": manifest["fingerprint"], "participants": [
        {"id": p["id"], "consented": False, "chess_background": None, "training_minutes": None, "sessions": {phase: None for phase in PHASES}}
        for p in roster], "responses": [], "games": []}
    write_json(out / "observations.template.json", template)
    (out / "facilitator.md").write_text(
        "# Learning and transfer pilot\n\n"
        "Recruit adults who know legal chess; record chess experience rather than assuming a population from an Elo label. Obtain consent. "
        "Keep anonymous IDs. Randomized assignments are frozen in private/answer-key.json. Do not give participants private answers or later-phase boards.\n\n"
        "1. First use: five-minute orientation to the assigned playing card, then the first-use tasks. Unaided participants receive only board/notation orientation.\n"
        "2. Practice: 60 minutes (20 reading, 20 worked examples, 20 applying rules to development positions). Use the assigned card and learning guide. "
        "Unaided participants spend the same time practicing chess without either card. Never train on assessment boards.\n"
        "3. Practiced transfer: immediately administer the next, previously unseen block.\n"
        "4. Retention: administer the last unseen block at least seven days later. Record extra practice and material access.\n"
        "5. Game benefit: arrange actual classical games (90+30) against a common, matched opponent pool with paired colours. Record the opponent and condition; "
        "the software does not invent outcomes. Keep training and opponent exposure comparable.\n\n"
        "For observed data set kind to human; record consent, chess_background, training_minutes, and ISO-8601 session timestamps with time zones. "
        "Each response needs participant, phase, task, move (UCI or null if abandoned), seconds, lookups, errors, abandoned, rule (ID or null), and explanation. "
        "Each optional game needs id, participant, phase, opponent, color (white/black), result (1/0.5/0), and time_control='90+30'. "
        "Use kind=synthetic for software fixtures. Placeholders and synthetic data never count as human validation.\n\n"
        "Report participant-clustered descriptive estimates, coverage and protocol deviations. Missing records remain missing. "
        "This small constructed-task pilot is not powered to establish human benefit; plan a larger study after observing variability. "
        "The automated benchmark score remains unchanged.\n")
    return {"path": str(out), "fingerprint": manifest["fingerprint"], "participants": participants,
            "tasks_per_person": len(bank), "human_validation": "not_measured"}


def number(value, name, *, integer=False):
    if type(value) not in ((int,) if integer else (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a nonnegative {'integer' if integer else 'number'}")
    return value


def analyse(directory, observations):
    directory = Path(directory)
    private = read_sealed(directory / "private" / "answer-key.json")
    data = json.loads(Path(observations).read_text())
    if data.get("study_fingerprint") != private["fingerprint"]: raise ValueError("observations belong to a different study")
    kind = data.get("kind")
    if kind not in ("human", "synthetic", "placeholder"): raise ValueError("kind must be human, synthetic, or placeholder")
    roster = {p["id"]: p for p in private["roster"]}
    observed, deviations = {}, []
    for p in data.get("participants", []):
        pid = p["id"]
        if pid not in roster or pid in observed: raise ValueError("unknown or duplicate participant")
        observed[pid] = p
        if kind != "human": continue
        if p.get("consented") is not True: raise ValueError(f"missing consent for {pid}")
        if not p.get("chess_background"): raise ValueError(f"missing chess background for {pid}")
        if number(p.get("training_minutes"), "training_minutes") < 60: deviations.append(f"{pid}: under 60 minutes training")
        dates = {}
        for phase, value in p.get("sessions", {}).items():
            if phase not in PHASES: raise ValueError("unknown phase")
            if value is not None:
                dates[phase] = datetime.fromisoformat(value)
                if dates[phase].utcoffset() is None: raise ValueError("session timestamps need time zones")
        if dates.get("retention") and (not dates.get("practiced") or (dates["retention"] - dates["practiced"]).total_seconds() < 7 * 86400):
            deviations.append(f"{pid}: retention measured before seven days")
        if dates.get("practiced") and dates.get("first_use") and dates["practiced"] <= dates["first_use"]:
            raise ValueError("practiced session must follow first use")
    rows, seen = [], set()
    for row in data.get("responses", []):
        pid, phase, task = row["participant"], row["phase"], row["task"]
        key = f"{pid}:{phase}:{task}"
        if key not in private["keys"] or key in seen: raise ValueError("unknown, misassigned, or duplicate response")
        seen.add(key)
        if pid not in observed: raise ValueError("response has no participant record")
        if kind == "human" and not observed[pid].get("sessions", {}).get(phase): raise ValueError("response has no session timestamp")
        if type(row.get("abandoned")) is not bool: raise ValueError("abandoned must be a boolean")
        seconds = number(row.get("seconds"), "seconds")
        for name in ("lookups", "errors"): number(row.get(name), name, integer=True)
        task_spec = next(t for t in roster[pid]["tasks"] if t["phase"] == phase and t["id"] == task)
        move = row.get("move")
        if move is None:
            if not row["abandoned"]: raise ValueError("missing move must be marked abandoned")
        else:
            try: chess.Move.from_uci(move)
            except (ValueError, TypeError): raise ValueError("move must be UCI notation or null")
        legal = move in [m.uci() for m in chess.Board(task_spec["fen"]).legal_moves]
        key_data = private["keys"][key]
        decision = key_data["decision"]
        rows.append({**row, "condition": roster[pid]["condition"], "seconds": seconds,
                     "legal": legal, "success": move in key_data["acceptable"],
                     "move_agreement": move in decision["permitted_moves"] if decision else None,
                     "rule_agreement": row.get("rule") == decision["rule"] if decision else None})
    games, game_ids = [], set()
    for game in data.get("games", []):
        if game["id"] in game_ids: raise ValueError("duplicate game")
        game_ids.add(game["id"])
        pid, phase = game["participant"], game["phase"]
        if pid not in observed or phase not in PHASES: raise ValueError("unknown game participant or phase")
        if type(game.get("result")) not in (int, float) or game["result"] not in (0, .5, 1): raise ValueError("invalid game result")
        if game.get("color") not in ("white", "black") or not game.get("opponent") or game.get("time_control") != "90+30":
            raise ValueError("game needs a colour, opponent and classical 90+30 time control")
        if kind == "human" and not observed[pid].get("sessions", {}).get(phase): raise ValueError("game has no session timestamp")
        games.append({**game, "condition": roster[pid]["condition"]})
    estimates = {}
    for condition in CONDITIONS:
        for phase in PHASES:
            group = [r for r in rows if r["condition"] == condition and r["phase"] == phase]
            played = [g for g in games if g["condition"] == condition and g["phase"] == phase]
            estimates[f"{condition}:{phase}"] = {
                "responses": len(group), "participants": len({r["participant"] for r in group}),
                **{name: interval([(r["participant"], r[name]) for r in group if r[name] is not None])
                   for name in ("success", "legal", "seconds", "lookups", "errors", "abandoned", "move_agreement", "rule_agreement")},
                "game_score": interval([(g["participant"], g["result"]) for g in played]),
                "games": len(played), "opponents": sorted({g["opponent"] for g in played})}
    observed_humans = kind == "human" and bool(rows or games)
    return {"study_fingerprint": private["fingerprint"], "kind": kind,
            "human_validation": "observed_pilot" if observed_humans else "not_measured",
            "coverage": {"observed_responses": len(rows), "expected_responses": len(private["keys"]),
                         "observed_participants": len({r["participant"] for r in rows} | {g["participant"] for g in games}), "expected_participants": len(roster)},
            "estimates": estimates, "deviations": deviations,
            "human_game_benefit": "descriptive control comparisons only" if observed_humans and games else None,
            "limitations": "Constructed tasks; missing responses are not failures or successes. Intervals cluster by participant. No causal or population-wide claim; no adjustment to the automated score."}
