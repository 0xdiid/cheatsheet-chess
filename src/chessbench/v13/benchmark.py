"""An opinionated score, with its evidence and limitations kept visible."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import random
import statistics

import chess

from . import fixtures, guide
from .chessrules import outcome
from .config import DEFAULTS
from .opponents import Opponent, OPPONENTS, DESCRIPTIONS
from .records import (digest, environment, freeze_manifest, interval, percentile,
                      read_sealed, seal, verify_source, write_json)
from .runtime import Interpreter

SCORE_SPEC = {
    "version": "constitution-score-1.5",
    "scale": [0, 100],
    "weights": {"arena": .70, "conversion": .20, "tactics": .10},
    "formula": "100 * (0.70 * arena + 0.20 * conversion + 0.10 * tactics) * completion * guide_factor",
    "arena": "Mean game score across the equally weighted opponents; win 1, draw 0.5, loss or unfinished 0.",
    "conversion": "Fraction of conversion games won; draws and unfinished games do not demonstrate conversion.",
    "tactics": "Mean success rate across the equally weighted task categories.",
    "completion": "Fraction of game/task decisions completing their rule and, when used, a full comparison at the requested calculation depth.",
    "guide_factor": "1 through 800 playing-card words, then 800 / words; hard maximum 1200 by default. Shared teaching material is reported separately.",
    "interpretation": "Automated constitution-quality proxy; neither Elo, win probability against people, nor measured human benefit.",
}


def fully_completed(turn):
    calculation = turn.get("calculation")
    if turn.get("rule") is None: return False
    if calculation is None: return turn["status"] == "selected"
    return (turn["status"] in ("selected", "budget_stop") and
            calculation["completed_depth"] >= calculation["requested_depth"])


def execution(turns):
    n = len(turns)
    return {"turns": n, "completion": sum(fully_completed(t) for t in turns) / n if n else 0,
            "statuses": dict(Counter(t["status"] for t in turns)),
            "fallbacks": sum(t["move"] is not None and t["rule"] is None for t in turns),
            "arithmetic_p95": percentile([t["effort"]["operations"].get("arithmetic", 0) for t in turns], .95),
            "work_p95": percentile([t["effort"]["spent"] for t in turns], .95),
            "imagined_positions_p95": percentile([t["effort"]["imagined_positions"] for t in turns], .95),
            "max_depth": max((t["effort"]["max_imagined_depth"] for t in turns), default=0),
            "calculations": sum(t.get("calculation") is not None for t in turns),
            "unfinished_calculations": sum(t.get("calculation") is not None and not fully_completed(t) for t in turns),
            "rule_usage": dict(Counter(t["rule"] for t in turns if t["rule"]))}


def game_summary(games):
    return {"games": len(games), "wins": sum(g["result"] == 1 for g in games),
            "draws": sum(g["result"] == .5 for g in games), "losses": sum(g["result"] == 0 for g in games),
            "unfinished": sum(g["result"] is None for g in games),
            "score": statistics.fmean(g["result"] or 0 for g in games) if games else 0,
            "score_bounds": [sum(g["result"] or 0 for g in games) / len(games),
                             sum(1 if g["result"] is None else g["result"] for g in games) / len(games)] if games else None,
            "interval": interval([(g["cluster"], g["result"] or 0) for g in games]),
            "terminations": dict(Counter(g["termination"] for g in games))}


def play_game(policy, settings, spec):
    board = chess.Board(spec.get("fen", chess.STARTING_FEN))
    for move in spec.get("opening", []): board.push_uci(move)
    if not board.is_valid(): raise ValueError("invalid initial game position")
    color = spec["color"] == "white"
    opponent, runner = Opponent(spec["opponent"], settings), Interpreter(policy, settings)
    rng = random.Random(spec["seed"])
    turns, moves, result, termination = [], [], None, "unfinished"
    for _ in range(settings.max_plies):
        ended = outcome(board)
        if ended is not None:
            result = .5 if ended.winner is None else float(ended.winner == color)
            termination = ended.termination.name.lower()
            break
        if board.turn == color:
            turn = runner.decide(board).to_dict()
            turn["fen"] = board.fen()
            turn["trace"] = [t for t in turn["trace"] if t["event"] in ("rule", "decision")]
            turns.append(turn)
            if turn["move"] is None:
                result, termination = 0, "policy_" + turn["status"]
                break
            move = chess.Move.from_uci(turn["move"])
        else:
            move = opponent.pick(board, rng)
        if move not in board.legal_moves:
            raise RuntimeError("interpreter or opponent produced an illegal move")
        board.push(move); moves.append(move.uci())
    else:
        ended = outcome(board)
        if ended is not None:
            result = .5 if ended.winner is None else float(ended.winner == color)
            termination = ended.termination.name.lower()
    return {**spec, "moves": moves, "result": result, "termination": termination,
            "turns": turns, "final_fen": board.fen()}


def game_specs(split, settings):
    openings = fixtures.OPENINGS[split]
    # One game per opening and colour: the constitution opponents are deterministic.
    n = min(settings.games_per_opponent, 2 * len(openings))
    specs = []
    for opponent in OPPONENTS:
        for i in range(n):
            pair = i // 2
            opening = openings[pair % len(openings)].split()
            specs.append({"id": f"{opponent}-{i}", "kind": "arena", "opponent": opponent,
                          "color": "white" if i % 2 == 0 else "black", "opening": opening,
                          "seed": settings.seed + pair + (50000 if split == "test" else 0),
                          "cluster": f"{opponent}:opening-{pair % len(openings)}"})
    for i, task in enumerate(fixtures.conversions(split)):
        specs.append({**task, "kind": "conversion", "opponent": "defender", "seed": settings.seed + 90000 + i // 2})
    return specs


def score_components(arena, conversion, tactics, completion, words):
    guide_factor = min(1.0, 800 / max(1, words))
    chess_quality = .7 * arena + .2 * conversion + .1 * tactics
    return {"value": round(100 * chess_quality * completion * guide_factor, 3),
            "scale": 100, "kind": "automated_proxy", "chess_quality": chess_quality,
            "arena": arena, "conversion": conversion, "tactics": tactics,
            "completion": completion, "guide_factor": guide_factor,
            "human_benefit": None, "spec": SCORE_SPEC["version"]}


def summarise(policy, settings, games, tasks):
    arena_games = [g for g in games if g["kind"] == "arena"]
    conversion_games = [g for g in games if g["kind"] == "conversion"]
    by_opponent = {name: game_summary([g for g in arena_games if g["opponent"] == name]) for name in sorted({g["opponent"] for g in arena_games})}
    by_task = {name: statistics.fmean(t["success"] for t in tasks if t["kind"] == name) for name in sorted({t["kind"] for t in tasks})}
    arena = statistics.fmean(v["score"] for v in by_opponent.values())
    conversion = statistics.fmean(g["result"] == 1 for g in conversion_games)
    tactics = statistics.fmean(by_task.values())
    turns = [t for g in games for t in g["turns"]] + [t["decision"] for t in tasks]
    executed = execution(turns)
    size = guide.complexity(policy, settings)
    return {"score": score_components(arena, conversion, tactics, executed["completion"], size["guide_words"]),
            "arena": {**game_summary(arena_games), "opponents": by_opponent},
            "conversion": game_summary(conversion_games),
            "tactics": {"tasks": len(tasks), "passed": sum(t["success"] for t in tasks), "by_category": by_task},
            "execution": executed, "complexity": size,
            "usability": {"status": "not_measured", "target": "classical play after familiarization and practice",
                          "note": "Score uses language constraints, procedure completion and guide size as proxies. Human learning and game benefit require observations."}}


def run(policy, out, settings=DEFAULTS, *, split="test", progress=None, provenance=None):
    if split not in ("development", "test"): raise ValueError("unknown evaluation split")
    fixtures.validate_splits()
    out = Path(out)
    size = guide.complexity(policy, settings)
    if size["guide_words"] > settings.guide_words: raise ValueError("playing card exceeds word limit")
    manifest = freeze_manifest(out, {"kind": "constitution-evaluation-1.5", "environment": environment(),
        "policy": policy.model_dump(), "settings": settings.model_dump(), "fixtures": fixtures.protocol(split),
        "score_spec": SCORE_SPEC, "opponents": DESCRIPTIONS, "provenance": provenance or {"author": "local"}})
    path = out / "report.json"
    if path.exists():
        report = read_sealed(path)
        if report["fingerprint"] != manifest["fingerprint"]: raise ValueError("report belongs to a different protocol")
        if report["status"] == "complete": return report
    guide.build(policy, out, settings)
    games, tasks = [], []
    try:
        specs = game_specs(split, settings)
        paths = [out / "games" / f"{spec['id']}.json" for spec in specs]
        missing = [spec for spec, game_path in zip(specs, paths) if not game_path.exists()]
        verify_source(manifest["environment"])
        if missing:
            if progress: progress(f"{policy.name}: playing {len(missing)} of {len(specs)} games")
            # Games are independent and deterministic, so worker count cannot change a result.
            with ProcessPoolExecutor() as pool:
                for spec, game in zip(missing, pool.map(play_game, *zip(*((policy, settings, s) for s in missing)))):
                    verify_source(manifest["environment"])
                    write_json(out / "games" / f"{spec['id']}.json", seal({**game, "fingerprint": manifest["fingerprint"]}))
        for game_path in paths:
            game = read_sealed(game_path)
            if game["fingerprint"] != manifest["fingerprint"]: raise ValueError("game checkpoint protocol mismatch")
            games.append(game)
        for task in fixtures.tasks(split):
            decision = Interpreter(policy, settings).decide(chess.Board(task["fen"])).to_dict()
            tasks.append({**task, "decision": decision, "success": decision["move"] in task["acceptable"]})
        report = {"status": "complete", "fingerprint": manifest["fingerprint"], "version": "1.5",
                  "name": policy.name, "split": split, "policy_sha256": digest(policy.model_dump()),
                  "policy_rules": [{"id": r.id, "name": r.name} for r in policy.rules],
                  "settings": settings.model_dump(), "default_protocol": settings.model_dump(exclude={"seed"}) == DEFAULTS.model_dump(exclude={"seed"}),
                  "provenance": provenance or {"author": "local"}, "games": games, "tasks": tasks,
                  **summarise(policy, settings, games, tasks)}
        verify_source(manifest["environment"])
        write_json(path, seal(report))
        return read_sealed(path)
    except Exception as exc:
        write_json(path, seal({"status": "infrastructure_failure", "fingerprint": manifest["fingerprint"],
                              "completed_games": len(games), "error": f"{type(exc).__name__}: {exc}"}))
        raise


def feedback(report):
    failures = [{"id": task["id"], "fen": task["fen"], "objective": task["kind"],
                 "played": task["decision"]["move"], "acceptable": task["acceptable"],
                 "status": task["decision"]["status"], "calculation": task["decision"]["calculation"]}
                for task in report["tasks"] if not task["success"]][:5]
    stopped = [t for g in report["games"] for t in g["turns"] if not fully_completed(t)][:3]
    return {"score": report["score"], "arena": report["arena"], "conversion": report["conversion"],
            "tactics": report["tactics"], "execution": report["execution"], "complexity": report["complexity"],
            "failed_examples": failures, "incomplete_examples": stopped,
            "unused_rules": [r["id"] for r in report.get("policy_rules", []) if r["id"] not in report["execution"]["rule_usage"]]}


def selection_key(report):
    # Feasibility first. Within a feasible class, optimize the SAME score the
    # final benchmark reports. Raw win count never overrides completion.
    forfeits = sum(g["termination"].startswith("policy_") for g in report["games"])
    completion = report["execution"]["completion"]
    feasible = forfeits == 0 and completion >= .95
    return (feasible, -forfeits, report["score"]["value"] if feasible else completion,
            report["score"]["value"], -report["complexity"]["guide_words"])
