"""Offline, randomized human-study packets and observed-outcome analysis."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import random
import statistics
from typing import Literal

import chess
import chess.svg
from pydantic import Field, model_validator

from .benchmark import interpreter
from .config import Settings
from .datasets import Suite
from .guide import render, complexity
from .labels import validate_labels
from .policy import Policy, Strict
from .records import digest, freeze_manifest, interval, percentile, write_json, seal, environment

CONTROL_GUIDE = """# Conventional chess advice

Check whether your king is in check. Look for checks, captures, and threats.
Before moving, consider what your opponent could capture in reply.
Develop knights and bishops, contest the central squares, and castle when safe.
Avoid moving the same piece repeatedly in the opening without a reason.
When ahead, consider simplifying; in endgames, use your king and advance pawns
carefully. These are suggestions, not an exact move-selection procedure.
"""
ARMS = ("constitution", "ordinary_advice", "unaided")


class Participant(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    stratum: str = Field(min_length=1, max_length=100)


class PositionResponse(Strict):
    participant: str
    position: str
    seconds: float = Field(ge=0, le=86400)
    move: str | None = None
    rule: str | None = None
    concept_answer: int | bool | str | None = None
    lookups: int = Field(default=0, ge=0)
    abandoned: bool = False
    procedure_verified: bool | None = None
    procedure_errors: list[str] = Field(default_factory=list, max_length=20)
    accounting_difficulties: str | None = Field(default=None, max_length=2000)


class GameResponse(Strict):
    participant: str
    game_id: str
    opponent: str
    opening_id: str
    color: Literal["white", "black"] | None = None
    time_control: str | None = None
    procedure_verified: bool | None = None
    result: float = Field(ge=0, le=1)
    termination: Literal["checkmate", "draw", "resignation", "clock", "truncated"]

    @model_validator(mode="after")
    def result_value(self):
        if self.result not in (0, .5, 1):
            raise ValueError("game score must be 0, 0.5, or 1")
        return self


class Responses(Strict):
    study_fingerprint: str
    observation_kind: Literal["human", "synthetic"]
    positions: list[PositionResponse] = Field(default_factory=list)
    games: list[GameResponse] = Field(default_factory=list)
    training_seconds: dict[str, float] = Field(default_factory=dict)
    # Optional later session, analyzed separately to avoid conflating retention
    # with initial comprehension and performance.
    retention: list[PositionResponse] = Field(default_factory=list)


def prepare(policy: Policy, suite: Suite, participants: list[Participant], settings: Settings,
            out: Path, *, labels=None, seed=0, training_minutes=20,
            decision_seconds=90, mode="execution", population="Casual adults who already know the legal rules of chess"):
    if mode not in ("execution", "advice") or training_minutes < 0 or decision_seconds < 1:
        raise ValueError("invalid study mode or time allowance")
    if not participants or len({p.id for p in participants}) != len(participants):
        raise ValueError("supply unique pseudonymous participant IDs")
    if suite.split == "test":
        raise ValueError("use a dedicated study/development suite; do not distribute the sealed model test suite")
    if complexity(policy, settings)["guide_words"] > settings.word_budget:
        raise ValueError("rendered guide exceeds the word budget; repair the policy")
    if labels:
        validate_labels(suite, labels)
    manifest = freeze_manifest(out, {"kind": "human-study-v1", "environment": environment(), "policy_sha256": digest(policy.model_dump()),
                                    "suite_sha256": digest(suite.model_dump()), "settings": settings.model_dump(),
                                    "labels": labels["content_sha256"] if labels else None,
                                    "participants": [p.model_dump() for p in participants],
                                    "seed": seed, "training_minutes": training_minutes,
                                    "decision_seconds": decision_seconds, "mode": mode,
                                    "population": population, "control_guide_sha256": digest(CONTROL_GUIDE),
                                    "design": "parallel arms; shuffled blocks within baseline-ability strata"})
    rng, assignment = random.Random(seed), {}
    strata = {}
    for p in participants:
        strata.setdefault(p.stratum, []).append(p.id)
    for ids in strata.values():
        rng.shuffle(ids)
        for i in range(0, len(ids), len(ARMS)):
            arms = list(ARMS)
            rng.shuffle(arms)
            assignment.update(zip(ids[i:i + len(ARMS)], arms))
    write_json(Path(out) / "private" / "assignments.json", assignment)
    key, questions = {}, {}
    for position in suite.positions:
        board = position.board()
        decision = interpreter(policy, settings).decide(board)
        concept = next((t for t in decision.trace if t["event"] == "definition" and t.get("depth", 0) == 0), None)
        key[position.id] = {"source_game": position.source_game, "fen": board.fen(),
                            "permitted_moves": decision.permitted_moves if decision.status not in ("invalid_procedure", "wall_timeout") else [], "rule": decision.rule,
                            "decision_status": decision.status, "effort": decision.effort,
                            "concept_answer": concept["result"] if concept else None,
                            "labels": labels["positions"][position.id] if labels else None}
        if concept:
            definition = next(d for d in policy.definitions if d.id == concept["id"])
            if definition.returns == "square":
                key[position.id]["concept_answer"] = chess.square_name(concept["result"])
            elif definition.returns == "color":
                key[position.id]["concept_answer"] = "white" if concept["result"] else "black"
            values = []
            for param in definition.parameters:
                value = concept["arguments"][param.name]
                if param.type == "square":
                    value = chess.square_name(value)
                elif param.type == "color":
                    value = "white" if value else "black"
                values.append(f"{param.name}={value}")
            questions[position.id] = f"Using the definition of {definition.term}, what is its value for {', '.join(values)}?"
    write_json(Path(out) / "private" / "answer-key.json", key)
    for participant in participants:
        arm = assignment[participant.id]
        packet = Path(out) / "participants" / participant.id
        packet.mkdir(parents=True, exist_ok=True)
        guide = render(policy, settings) if arm == "constitution" else CONTROL_GUIDE if arm == "ordinary_advice" else "# Unaided play\n\nUse your own chess knowledge.\n"
        (packet / "guide.md").write_text(guide)
        positions = list(suite.positions)
        random.Random(f"{seed}:{participant.id}").shuffle(positions)
        instructions = [f"# Participant {participant.id}", "",
                        f"You have {training_minutes} minutes to study your assigned guide, then up to {decision_seconds} seconds per position. The guide remains available. Your task is {'to execute its stated procedure' if arm == 'constitution' and mode == 'execution' else 'to choose the move you would play'}. No chess engine or live assistant may supply moves.", "",
                        "The facilitator records elapsed time, guide lookups, the selected move, and any abandonment. Moves can be spoken or written on the worksheet; the facilitator transcribes UCI coordinates in the JSON record.", ""]
        responses = []
        for i, position in enumerate(positions, 1):
            board = position.board()
            replay, notation = chess.Board(position.initial_fen), []
            for move in position.moves:
                parsed = chess.Move.from_uci(move)
                notation.append(replay.san(parsed))
                replay.push(parsed)
            (packet / f"{position.id}.svg").write_text(chess.svg.board(board, size=420, orientation=board.turn))
            instructions += [f"## Position {i} ({position.id})", "", f"{'White' if board.turn else 'Black'} to move.", "",
                             f"![Chess position]({position.id}.svg)", "",
                             f"Game record: {' '.join(notation) or '(starts from the displayed position)'}. The facilitator can replay the record when a rule needs it.", "",
                             "Move: ______  Rule (if applicable): ______  Seconds: ______  Lookups: ______", "",
                             "Procedure errors or accounting difficulties: ____________________", ""]
            if arm == "constitution" and position.id in questions:
                instructions += [questions[position.id], "", "Answer: ______", ""]
            responses.append({"participant": participant.id, "position": position.id, "seconds": 0.0,
                              "move": None, "rule": None, "concept_answer": None, "lookups": 0, "abandoned": False,
                              "procedure_verified": None, "procedure_errors": [], "accounting_difficulties": None})
        (packet / "worksheet.md").write_text("\n".join(instructions))
        write_json(packet / "response-template.json", {"study_fingerprint": manifest["fingerprint"],
                   "observation_kind": "human", "positions": responses, "games": [], "training_seconds": {}, "retention": []})
    (Path(out) / "protocol.md").write_text(
        f"# Study protocol\n\nPopulation: {population}. Mode: {mode}.\n\n"
        "Record baseline chess ability before assignment; put those strata in the participant registry. "
        "Keep the private directory with the facilitator. Give each participant only their assigned packet. "
        "Use a stopwatch; replace every response-template placeholder with an observation or mark abandonment. "
        "Use the same opponent pool, time control, and balanced colors for every arm in the game phase. "
        "Record game IDs, opponents, opening IDs, colors, time controls, procedure verification, results, and truncations. Avoid post-training unaided crossover. "
        "In execution mode the facilitator tracks the guide's work/memory stopping rules; the participant's separate time allowance still applies. "
        "Record procedure errors and accounting difficulties verbatim. Facilitator-assisted accounting does not establish independent human execution. "
        "Set procedure_verified only when the facilitator has checked the participant's actual steps against the guide; move agreement alone is insufficient. "
        "Collect a later session separately in retention; report its delay with the published study.\n\n"
        "This is a pilot until a power analysis based on participant variability supports a larger claim. "
        "Missing responses and truncations are reported, not silently removed. Synthetic observations cannot establish human usability. "
        "The bundled ordinary-advice control is fixed and versioned; all arms receive the same task time allowance.\n")
    return manifest


def crossed_interval(rows, seed=0, samples=1000):
    """Two-way bootstrap of participants and source games (crossed factors)."""
    if not rows:
        return {"mean": None, "ci95": None, "n": 0}
    people = sorted({r[0] for r in rows})
    games = sorted({r[1] for r in rows})
    result = {"mean": statistics.fmean(r[2] for r in rows), "ci95": None, "n": len(rows),
              "participants": len(people), "source_games": len(games)}
    if len(people) < 2 or len(games) < 2:
        return result
    if len({r[2] for r in rows}) == 1:
        result["ci_note"] = "constant observations: no informative bootstrap interval"
        return result
    rng, boot = random.Random(seed), []
    for _ in range(samples):
        pc, gc = Counter(rng.choices(people, k=len(people))), Counter(rng.choices(games, k=len(games)))
        total = sum(pc[p] * gc[g] for p, g, _ in rows)
        if total:
            boot.append(sum(pc[p] * gc[g] * v for p, g, v in rows) / total)
    bounds = [percentile(boot, .025), percentile(boot, .975)]
    if bounds[0] == bounds[1]:
        result["ci_note"] = "degenerate crossed bootstrap: no informative interval"
    else:
        result["ci95"] = bounds
    return result


def contrast_interval(rows_a, rows_b, seed=0, samples=1000):
    if not rows_a or not rows_b:
        return {"mean": None, "ci95": None}
    mean = statistics.fmean(v for _, _, v in rows_a) - statistics.fmean(v for _, _, v in rows_b)
    result = {"mean": mean, "ci95": None}
    people_a, people_b = sorted({p for p, _, _ in rows_a}), sorted({p for p, _, _ in rows_b})
    games = sorted({g for _, g, _ in rows_a + rows_b})
    if min(len(people_a), len(people_b), len(games)) < 2:
        return result
    rng, differences = random.Random(seed), []
    for _ in range(samples):
        gc = Counter(rng.choices(games, k=len(games)))
        means = []
        for people, rows in ((people_a, rows_a), (people_b, rows_b)):
            pc = Counter(rng.choices(people, k=len(people)))
            weight = sum(pc[p] * gc[g] for p, g, _ in rows)
            means.append(sum(pc[p] * gc[g] * v for p, g, v in rows) / weight if weight else None)
        if all(m is not None for m in means):
            differences.append(means[0] - means[1])
    if len(set(differences)) > 1:
        result["ci95"] = [percentile(differences, .025), percentile(differences, .975)]
    return result


def analyse(study_dir: Path, responses: Responses):
    manifest = json.loads((Path(study_dir) / "manifest.json").read_text())
    if responses.study_fingerprint != manifest["fingerprint"]:
        raise ValueError("responses belong to another study")
    assignments = json.loads((Path(study_dir) / "private" / "assignments.json").read_text())
    key = json.loads((Path(study_dir) / "private" / "answer-key.json").read_text())
    if any(p not in assignments or not 0 <= t <= manifest["training_minutes"] * 60 for p, t in responses.training_seconds.items()):
        raise ValueError("training observation exceeds protocol or names an unknown participant")

    def position_rows(items):
        seen, rows = set(), []
        for response in items:
            ident = (response.participant, response.position)
            if ident in seen or response.participant not in assignments or response.position not in key:
                raise ValueError("duplicate or unknown participant/position response")
            seen.add(ident)
            answer = key[response.position]
            if not response.abandoned and (not response.move or response.seconds <= 0):
                raise ValueError("replace template placeholders with timed moves or mark abandonment")
            try:
                legal = response.move is not None and chess.Move.from_uci(response.move) in chess.Board(answer["fen"]).legal_moves
            except ValueError:
                legal = False
            row = {**response.model_dump(), "arm": assignments[response.participant], "source_game": answer["source_game"],
                   "legal": legal, "within_time": response.seconds <= manifest["decision_seconds"],
                   "compliant_move": response.move in answer["permitted_moves"] and not response.abandoned,
                   "correct_rule": response.rule == answer["rule"] and answer["rule"] is not None,
                   "concept_correct": (type(response.concept_answer) is type(answer["concept_answer"]) and response.concept_answer == answer["concept_answer"]) if answer["concept_answer"] is not None else None,
                   "operations": answer["effort"].get("operations", {})}
            if answer["labels"]:
                label = answer["labels"]["moves"].get(response.move)
                row["accuracy"] = bool(label and label["acceptable"] and not response.abandoned)
            rows.append(row)
        return rows

    rows, retention = position_rows(responses.positions), position_rows(responses.retention)
    def summaries(observations):
        result = {}
        for arm in ARMS:
            subset = [r for r in observations if r["arm"] == arm]
            npeople = sum(a == arm for a in assignments.values())
            result[arm] = {"assigned_participants": npeople, "observed_participants": len({r["participant"] for r in subset}),
                           "missing_positions": npeople * len(key) - len(subset),
                           "abandoned": sum(r["abandoned"] for r in subset),
                           "guide_lookups": sum(r["lookups"] for r in subset),
                           "procedure_error_count": sum(len(r["procedure_errors"]) for r in subset),
                           "accounting_difficulty_count": sum(bool(r["accounting_difficulties"]) for r in subset),
                           "decision_seconds": crossed_interval([(r["participant"], r["source_game"], r["seconds"]) for r in subset]),
                           "within_time": crossed_interval([(r["participant"], r["source_game"], float(r["within_time"] and not r["abandoned"])) for r in subset]),
                           "accuracy": crossed_interval([(r["participant"], r["source_game"], float(r["accuracy"])) for r in subset if "accuracy" in r])}
            if arm == "constitution":
                result[arm]["verified_executions"] = sum(r["procedure_verified"] is True and not r["procedure_errors"] for r in subset)
                for metric in ("compliant_move", "correct_rule", "concept_correct"):
                    result[arm][metric] = crossed_interval([(r["participant"], r["source_game"], float(r[metric])) for r in subset if r[metric] is not None])
        return result
    games, seen_games = [], set()
    for game in responses.games:
        if game.participant not in assignments or game.game_id in seen_games:
            raise ValueError("duplicate game or unknown participant")
        seen_games.add(game.game_id)
        games.append({**game.model_dump(), "arm": assignments[game.participant]})
    game_stats = {}
    for arm in ARMS:
        subset = [g for g in games if g["arm"] == arm]
        game_stats[arm] = {"games": len(subset), "truncated": sum(g["termination"] == "truncated" for g in subset),
                           "colors": dict(Counter(g.get("color") or "unrecorded" for g in subset)),
                           "time_controls": dict(Counter(g.get("time_control") or "unrecorded" for g in subset)),
                           "verified_procedure_games": sum(g.get("procedure_verified") is True for g in subset),
                           "score": crossed_interval([(g["participant"], g["opening_id"], g["result"]) for g in subset if g["termination"] != "truncated"]),
                           "conservative_score": crossed_interval([(g["participant"], g["opening_id"], g["result"] if g["termination"] != "truncated" else 0) for g in subset])}
    differences = {}
    for control in ("unaided", "ordinary_advice"):
        a, b = game_stats["constitution"]["score"]["mean"], game_stats[control]["score"]["mean"]
        differences[control] = {"score_difference": a - b if a is not None and b is not None else None,
                                "interval": contrast_interval(
                                    [(g["participant"], g["opening_id"], g["result"]) for g in games if g["arm"] == "constitution" and g["termination"] != "truncated"],
                                    [(g["participant"], g["opening_id"], g["result"]) for g in games if g["arm"] == control and g["termination"] != "truncated"]),
                                "note": "descriptive difference; examine group CIs and baseline/opponent balance before causal claims"}
    return seal({"study_fingerprint": manifest["fingerprint"], "observation_kind": responses.observation_kind,
            "policy_sha256": manifest["policy_sha256"],
            "conditions": {k: manifest[k] for k in ("population", "mode", "training_minutes", "decision_seconds", "settings")},
            "usability_status": "observed_pilot" if responses.observation_kind == "human" and rows else "not_measured",
            "mode": manifest["mode"], "positions": summaries(rows), "retention": summaries(retention),
            "games": game_stats, "benefit_vs_control": differences, "training_seconds": responses.training_seconds,
            "rows": rows, "game_rows": games, "note": "Usability observations do not alone establish improved game strength; CIs resample participants and source games."})


def plan_sample_size(report: dict, *, effect=.1, power=.8, alpha=.05):
    """Pilot-based normal-approximation planning on independent participant means."""
    import math
    if report.get("observation_kind") != "human" or not 0 < effect < 1 or not .5 < power < 1 or not 0 < alpha < .5:
        raise ValueError("requires human observations, effect in (0,1), power in (.5,1), alpha in (0,.5)")
    by_arm = {arm: {} for arm in ARMS}
    for row in report["game_rows"]:
        if row["termination"] != "truncated":
            by_arm[row["arm"]].setdefault(row["participant"], []).append(row["result"])
    variances = {}
    for arm, people in by_arm.items():
        means = [statistics.fmean(games) for games in people.values()]
        if len(means) < 3:
            raise ValueError("sample-size planning requires at least three observed participants with games in every arm")
        variances[arm] = statistics.variance(means)
    if not any(variances.values()):
        raise ValueError("pilot has zero observed variance; more data is needed for a defensible plan")
    normal = statistics.NormalDist()
    # Bonferroni allocation for two prespecified guide-versus-control contrasts.
    z = normal.inv_cdf(1 - alpha / 4) + normal.inv_cdf(power)
    per_contrast = {arm: max(3, math.ceil(z * z * (variances["constitution"] + variances[arm]) / effect**2))
                    for arm in ("unaided", "ordinary_advice")}
    return {"status": "planning_approximation", "effect_in_game_score": effect, "power": power,
            "familywise_alpha": alpha, "participants_per_arm": max(per_contrast.values()),
            "per_contrast": per_contrast, "participant_mean_variances": variances,
            "note": "Assumes comparable games per participant and opponent balance; small pilots give uncertain variance estimates. Reassess with more observations."}


def calibrate(report: dict, seed=0):
    """Nonnegative timing regression; participant-held-out validation, never auto-promoted."""
    if report.get("observation_kind") != "human":
        raise ValueError("human timing calibration requires observed human responses")
    rows = [r for r in report["rows"] if r["arm"] == "constitution" and r["compliant_move"] and r.get("procedure_verified") is True and not r["abandoned"] and not r.get("procedure_errors")]
    participants = sorted({r["participant"] for r in rows})
    if len(participants) < 8 or len(rows) < 20:
        raise ValueError("calibration needs at least 8 participants and 20 correctly executed observations")
    random.Random(seed).shuffle(participants)
    held_out = set(participants[:max(2, len(participants) // 4)])
    train = [r for r in rows if r["participant"] not in held_out]
    test = [r for r in rows if r["participant"] in held_out]
    features = sorted({k for r in rows for k in r["operations"]})
    scales = [max(1, max(r["operations"].get(k, 0) for r in train)) for k in features]
    def vector(r):
        return [1.] + [r["operations"].get(k, 0) / scale for k, scale in zip(features, scales)]
    xs, ys = [vector(r) for r in train], [r["seconds"] for r in train]
    weights, pred = [0.] * (len(features) + 1), [0.] * len(train)
    for _ in range(300):
        for j in range(len(weights)):
            numerator = sum(x[j] * (y - pv + x[j] * weights[j]) for x, y, pv in zip(xs, ys, pred))
            denominator = sum(x[j] ** 2 for x in xs) + .01
            new = max(0., numerator / denominator)
            pred = [pv + x[j] * (new - weights[j]) for x, pv in zip(xs, pred)]
            weights[j] = new
    errors = [abs(r["seconds"] - sum(w * v for w, v in zip(weights, vector(r)))) for r in test]
    return {"status": "provisional_fit", "study_fingerprint": report["study_fingerprint"],
            "seed": seed, "held_out_participants": sorted(held_out), "train_n": len(train), "test_n": len(test),
            "seconds_intercept": weights[0], "seconds_per_operation": {k: w / s for k, w, s in zip(features, weights[1:], scales)},
            "held_out_mae_seconds": statistics.fmean(errors),
            "note": "Fit to correct executions of this guide and population. Correlated operations limit coefficient identification; this does not validate a universal tariff."}
