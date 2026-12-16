"""Policy games, diagnostics, immutable runs, and separated outcome reporting."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import random
import shutil
import statistics

import chess
import chess.engine

from ..config import OpponentCfg
from ..scoring.referee import make_opponent
from .config import Opponent, Settings
from .datasets import Suite
from .guide import complexity, render
from .labels import validate_labels
from .policy import Policy
from .records import digest, environment, file_hash, freeze_manifest, interval, percentile, write_json, seal, read_sealed, verify_source
from .runtime import Interpreter


def interpreter(policy: Policy, settings: Settings):
    return Interpreter(policy, settings.effort_budget, costs=settings.costs,
                       max_memory=settings.max_memory, wall_seconds=settings.move_timeout)


def opponent_spec(opponent: Opponent):
    result = opponent.model_dump()
    if opponent.kind in ("stockfish", "uci"):
        cmd = opponent.command or [opponent.engine]
        binary = shutil.which(cmd[0])
        if binary is None:
            raise FileNotFoundError(f"opponent executable not found: {cmd[0]}")
        result["executable_sha256"] = file_hash(Path(binary))
        result["model_sha256"] = {f: file_hash(Path(f)) for f in opponent.model_files}
    return result


class EngineOpponent:
    def __init__(self, spec: Opponent):
        self.spec = spec
        self.engine = chess.engine.SimpleEngine.popen_uci(spec.command or [spec.engine])
        try:
            opts = dict(spec.options)
            if "Threads" in self.engine.options:
                opts.setdefault("Threads", 1)
            if "Hash" in self.engine.options:
                opts.setdefault("Hash", 16)
            if spec.uci_elo is not None:
                opts.update(UCI_LimitStrength=True, UCI_Elo=spec.uci_elo)
            self.engine.configure(opts)
        except Exception:
            self.engine.quit()
            raise
        self.game = None

    def reset(self):
        self.game = object()

    def pick(self, board, rng):
        limit = chess.engine.Limit(nodes=self.spec.nodes) if self.spec.nodes else chess.engine.Limit(depth=self.spec.depth)
        result = self.engine.play(board, limit, game=self.game)
        if result.move is None:
            raise RuntimeError("opponent returned no move")
        return result.move

    def close(self):
        self.engine.quit()


def make_v1_opponent(spec: Opponent):
    if spec.kind in ("stockfish", "uci"):
        return EngineOpponent(spec)
    return make_opponent(OpponentCfg(spec.name, spec.kind, spec.nominal_elo), "stockfish")


def play_game(policy: Policy, opponent, settings: Settings, *, color: bool,
              seed: int, cluster: str, initial_fen=chess.STARTING_FEN, opening_moves=()):
    board = chess.Board(initial_fen)
    for move in opening_moves:
        board.push_uci(move)
    if hasattr(opponent, "reset"):
        opponent.reset()
    rng, runner = random.Random(seed), interpreter(policy, settings)
    turns, moves, remaining = [], list(opening_moves), settings.game_effort_budget
    result, termination = None, "truncated"
    for _ in range(settings.max_plies):
        outcome = board.outcome(claim_draw=True)
        if outcome:
            result = .5 if outcome.winner is None else float(outcome.winner == color)
            termination = outcome.termination.name.lower()
            break
        if board.turn == color:
            decision = runner.decide(board, remaining_game_effort=remaining)
            if remaining is not None:
                remaining -= decision.effort["spent"]
            row = decision.to_dict()
            # Complete traces are retained for direct trace/probe commands.
            # Games retain candidates/decisions rather than millions of reads.
            row["trace"] = [t for t in row["trace"] if t["event"] in ("candidate", "decision", "shortlist", "rule_start", "guard", "error")]
            row["fen"] = board.fen()
            turns.append(row)
            if decision.move is None or decision.status in ("invalid_procedure", "wall_timeout"):
                result, termination = 0.0, f"policy_{decision.status}"
                break
            move = chess.Move.from_uci(decision.move)
        else:
            move = opponent.pick(board, rng)
        if move not in board.legal_moves:
            raise RuntimeError("trusted interpreter or opponent returned an illegal move")
        board.push(move)
        moves.append(move.uci())
    else:
        outcome = board.outcome(claim_draw=True)
        if outcome:
            result = .5 if outcome.winner is None else float(outcome.winner == color)
            termination = outcome.termination.name.lower()
    return {"cluster": cluster, "seed": seed, "color": "white" if color else "black",
            "initial_fen": initial_fen, "opening_moves": list(opening_moves), "moves": moves,
            "result": result, "termination": termination, "policy_turns": turns,
            "game_effort_spent": sum(t["effort"]["spent"] for t in turns)}


def rule_activity(turns, policy=None):
    ids = [r.id for r in policy.rules] if policy else sorted({t["rule"] for t in turns if t["rule"]})
    result = {rid: {"visited": 0, "guard_passed": 0, "selected": 0, "interrupted": 0} for rid in ids}
    for turn in turns:
        if turn["rule"] in result and turn["move"] is not None:
            result[turn["rule"]]["selected"] += 1
        for event in turn.get("trace", []):
            rid = event.get("rule")
            if rid in result and event["event"] == "rule_start":
                result[rid]["visited"] += 1
            if rid in result and event["event"] == "guard" and event["result"]:
                result[rid]["guard_passed"] += 1
            interrupted = event.get("interrupted_rule")
            if interrupted in result:
                result[interrupted]["interrupted"] += 1
    return {"rules": result, "never_selected": [rid for rid, counts in result.items() if not counts["selected"]],
            "fallback_turns": sum(t["move"] is not None and t["rule"] is None for t in turns),
            "note": "Observed activation only; an unused rule is not proven unreachable."}


def summarise_games(games, policy=None):
    finished = [g for g in games if g["result"] is not None]
    turns = [t for g in games for t in g["policy_turns"]]
    spent = [t["effort"]["spent"] for t in turns]
    by_opponent = {}
    for name in sorted({g["opponent"] for g in games}):
        subset = [g for g in games if g["opponent"] == name]
        by_opponent[name] = {"games": len(subset), "truncated": sum(g["result"] is None for g in subset),
                             "score": interval([(g["cluster"], g["result"]) for g in subset if g["result"] is not None])}
    return {
        "strength": {"completed_score": interval([(g["cluster"], g["result"]) for g in finished]),
                     "conservative_score": interval([(g["cluster"], g["result"] if g["result"] is not None else 0) for g in games]),
                     "optimistic_score": interval([(g["cluster"], g["result"] if g["result"] is not None else 1) for g in games]),
                     "wins": sum(g["result"] == 1 for g in finished),
                     "draws": sum(g["result"] == .5 for g in finished),
                     "losses": sum(g["result"] == 0 for g in finished),
                     "terminations": dict(Counter(g["termination"] for g in games)),
                     "truncated": len(games) - len(finished), "per_opponent": by_opponent,
                     "note": "game score against this fixed pool, not a human Elo estimate"},
        "execution": {"turns": len(turns), "statuses": dict(Counter(t["status"] for t in turns)),
                      **rule_activity(turns, policy),
                      "effort_median": percentile(spent, .5), "effort_p95": percentile(spent, .95),
                      "effort_max": max(spent, default=0),
                      "peak_memory": max((t["effort"].get("peak_memory", 0) for t in turns), default=0)},
        "usability": {"status": "not_measured", "effort_model": "provisional", "assisted_game_score": None},
    }


def probe(policy: Policy, suite: Suite, settings: Settings, labels: dict | None = None, *, traces=False):
    length = complexity(policy, settings)
    if length["guide_words"] > settings.word_budget:
        raise ValueError("rendered guide exceeds the word budget; repair the policy")
    if labels is not None:
        validate_labels(suite, labels)
    rows, decisions = [], []
    for position in suite.positions:
        decision = interpreter(policy, settings).decide(position.board())
        decisions.append(decision.to_dict())
        row = {"id": position.id, "source_game": position.source_game, "tags": position.tags,
               "move": decision.move, "status": decision.status, "effort": decision.effort,
               "rule": decision.rule, "permitted_moves": decision.permitted_moves, "error": decision.error}
        if decision.error:
            row["diagnostic"] = next((t for t in decision.trace if t["event"] == "error"), None)
        if traces:
            row["trace"] = decision.trace
        if labels:
            label = labels["positions"][position.id]
            effective_move = decision.move if decision.status not in ("invalid_procedure", "wall_timeout") else None
            row["label"] = label["moves"].get(effective_move, {
                "acceptable": False, "loss_cp": 1000, "raw_loss_cp": None,
                "unstable": False, "blunder": True, "missed_forced_mate": False,
                "allowed_forced_mate": False})
            row["random_accuracy"] = label["random_accuracy"]
        rows.append(row)
    result = {"positions": len(rows), "suite_sha256": digest(suite.model_dump()),
              "policy_sha256": digest(policy.model_dump()), "environment": environment(),
              "settings": settings.model_dump(), "complexity": length,
              "split": suite.split, "source_kind": suite.source_kind,
              "weighting": "one vote per distinct position; tags overlap; CIs resample source games",
              "execution": dict(Counter(r["status"] for r in rows)), "rule_activity": rule_activity(decisions, policy), "rows": rows}
    if labels:
        def metrics(subset):
            return {"n": len(subset), "accuracy": interval([(r["source_game"], float(r["label"]["acceptable"])) for r in subset]),
                    "mean_loss_cp": statistics.fmean(r["label"]["loss_cp"] for r in subset),
                    "blunder_rate": statistics.fmean(r["label"]["blunder"] for r in subset),
                    "missed_forced_mates": sum(r["label"]["missed_forced_mate"] for r in subset),
                    "unstable_labels": sum(r["label"]["unstable"] for r in subset),
                    "random_accuracy": statistics.fmean(r["random_accuracy"] for r in subset)}
        result.update(metrics(rows))
        result["per_class"] = {tag: metrics([r for r in rows if tag in r["tags"]])
                               for tag in sorted({t for r in rows for t in r["tags"]})}
        stable = [r for r in rows if not r["label"]["unstable"]]
        result["stable_only"] = metrics(stable) if stable else None
        result["label_sha256"] = labels["content_sha256"]
    return seal(result)


def run(policy: Policy, settings: Settings, out: Path, *, suite: Suite | None = None,
        labels: dict | None = None, openings: Suite | None = None, provenance=None):
    length = complexity(policy, settings)
    if length["guide_words"] > settings.word_budget:
        raise ValueError(f"guide has {length['guide_words']} words, exceeding {settings.word_budget}; repair the policy (nothing is trimmed)")
    specs = [opponent_spec(o) for o in settings.opponents]
    manifest = freeze_manifest(out, {"environment": environment(), "policy": policy.model_dump(),
                                    "settings": settings.model_dump(), "opponents": specs,
                                    "suite": digest(suite.model_dump()) if suite else None,
                                    "labels": labels["content_sha256"] if labels else None,
                                    "openings": digest(openings.model_dump()) if openings else None,
                                    "provenance": provenance or {"author": "local"}})
    report_path = Path(out) / "report.json"
    if report_path.exists():
        existing = read_sealed(report_path)
        if existing.get("fingerprint") != manifest["fingerprint"]:
            raise ValueError("report fingerprint does not match manifest")
        if existing.get("status") == "complete":
            return existing
    (Path(out) / "guide.md").write_text(render(policy, settings))
    write_json(Path(out) / "constitution.json", policy.model_dump())
    games = []
    try:
        for opponent_cfg in settings.opponents:
            opponent = make_v1_opponent(opponent_cfg)
            try:
                for i in range(settings.games_per_opponent):
                    verify_source(manifest["environment"])
                    pair = i // 2
                    opening = openings.positions[pair % len(openings.positions)] if openings else None
                    cluster = f"{opponent_cfg.name}:{opening.source_game}" if opening else f"{opponent_cfg.name}:{settings.seed}:{pair}"
                    game_path = Path(out) / "games" / f"{digest([cluster, settings.seed, pair])[:12]}-{i % 2}.json"
                    if game_path.exists():
                        game = read_sealed(game_path)
                        if game.get("experiment_fingerprint") != manifest["fingerprint"]:
                            raise ValueError("game checkpoint belongs to another experiment")
                    else:
                        game = play_game(policy, opponent, settings, color=i % 2 == 0,
                                         seed=settings.seed + pair, cluster=cluster,
                                         initial_fen=opening.initial_fen if opening else chess.STARTING_FEN,
                                         opening_moves=opening.moves if opening else ())
                        game["opponent"] = opponent_cfg.name
                        verify_source(manifest["environment"])
                        game["experiment_fingerprint"] = manifest["fingerprint"]
                        game = seal(game)
                        write_json(game_path, game)
                    games.append(game)
            finally:
                opponent.close()
        report = {"status": "complete", "fingerprint": manifest["fingerprint"], "name": policy.name,
                  "tier": settings.tier, "complexity": length, **summarise_games(games, policy),
                  "probe": probe(policy, suite, settings, labels) if suite else None,
                  "games": games, "provenance": provenance or {"author": "local"}}
        report["policy_sha256"] = digest(policy.model_dump())
        # A tier name alone is not a comparison contract.
        report["comparison_group"] = digest({"environment": manifest["environment"], "settings": {k: v for k, v in settings.model_dump().items() if k != "seed"},
                                             "opponents": specs, "suite": manifest["suite"], "labels": manifest["labels"], "openings": manifest["openings"],
                                             "author_protocol": (provenance or {}).get("author_protocol")})
        verify_source(manifest["environment"])
        report = seal(report)
        write_json(report_path, report)
        return report
    except Exception as exc:
        write_json(report_path, seal({"status": "infrastructure_failure", "fingerprint": manifest["fingerprint"],
                                 "error": f"{type(exc).__name__}: {exc}", "completed_games": len(games),
                                 "retry": "rerun the identical command; completed game checkpoints are reused"}))
        raise


def leaderboard(root: Path, study_reports: list[Path] | None = None):
    groups, failures = {}, []
    for path in sorted(Path(root).rglob("report.json")):
        report = json.loads(path.read_text())
        if "comparison_group" not in report:
            if report.get("status") in ("infrastructure_failure", "invalid_submission"):
                failures.append({"path": str(path), **report})
            continue  # v0 records never enter a v1 comparison
        report = read_sealed(path)
        groups.setdefault(report["comparison_group"], []).append((path, report))
    results = []
    for group, entries in groups.items():
        # Aggregate independent trials by author mode and policy name, with a
        # policy hash for local submissions. Repeated rows are not new trials.
        by_model = {}
        seen = set()
        for path, report in entries:
            if report["fingerprint"] in seen:
                continue
            seen.add(report["fingerprint"])
            provenance = report["provenance"]
            key = (provenance.get("model", f"{report['name']} [{report['policy_sha256'][:8]}]"), provenance.get("mode", "local"))
            by_model.setdefault(key, []).append((path, report))
        rows = []
        for (model, mode), trials in by_model.items():
            scores = [t["strength"]["conservative_score"]["mean"] for _, t in trials]
            effort = [t["execution"]["effort_p95"] for _, t in trials]
            rows.append({"model": model, "mode": mode, "trials": len(trials),
                         "score": interval([(t["fingerprint"], s) for (_, t), s in zip(trials, scores)]),
                         "effort_p95": statistics.fmean(e for e in effort if e is not None) if any(e is not None for e in effort) else None,
                         "guide_words": statistics.fmean(t["complexity"]["guide_words"] for _, t in trials),
                         "usability": "not_measured", "policy_hashes": sorted({t["policy_sha256"] for _, t in trials}),
                         "comparison_fingerprints": sorted({t["provenance"]["comparison_fingerprint"] for _, t in trials if "comparison_fingerprint" in t["provenance"]}),
                         "paths": [str(p) for p, _ in trials]})
        results.append({"comparison_group": group, "rows": sorted(rows, key=lambda r: -r["score"]["mean"]),
                        "note": "Pareto status uses provisional work and reference size, not measured human usability"})
    comparisons = []
    for path in sorted(Path(root).rglob("comparison.json")):
        value = json.loads(path.read_text())
        if "content_sha256" in value:
            value = read_sealed(path)
        comparisons.append({"path": str(path), **value})
    for path in sorted(Path(root).rglob("failure.json")):
        failure = json.loads(path.read_text())
        if failure.get("status") != "resolved":
            failures.append({"path": str(path), **failure})
    for group in results:
        for row in group["rows"]:
            related = [f for f in failures if f.get("status") == "infrastructure_failure" and
                       f.get("provenance", {}).get("model") == row["model"] and f.get("provenance", {}).get("mode") == row["mode"] and
                       (not row["comparison_fingerprints"] or f.get("provenance", {}).get("comparison_fingerprint") in row["comparison_fingerprints"])]
            row["unresolved_failures"] = len(related)
            matched = {c["fingerprint"]: c for c in comparisons if c.get("fingerprint") in row["comparison_fingerprints"]}
            row["completed_trials"] = row["trials"]
            if matched:
                attempts = [(f"{fingerprint}:{a['trial']}", a["score"]) for fingerprint, c in matched.items()
                            for a in c["attempts"] if a["model"] == row["model"] and a["score"] is not None]
                row["score"] = interval(attempts)
                row["trials"] = sum(c["models"][row["model"]]["requested"] for c in matched.values())
            row["publication_eligible"] = bool(matched) and all(c["models"][row["model"]].get("publication_eligible", False) for c in matched.values())
            row["rankable"] = not related and (row["mode"] == "local" or row["publication_eligible"])
            row["human_studies"] = []
            for path in study_reports or []:
                observed = read_sealed(path)
                if observed.get("policy_sha256") in row["policy_hashes"] and observed.get("usability_status") == "observed_pilot":
                    row["human_studies"].append({"path": str(path), "policy_sha256": observed["policy_sha256"],
                                                "status": observed["usability_status"], "conditions": observed["conditions"],
                                                "positions": observed["positions"]["constitution"], "benefit": observed["benefit_vs_control"]})
            if row["human_studies"]:
                row["usability"] = "observed_pilot; see population, conditions, and policy coverage"
        group["rows"].sort(key=lambda r: -(r["score"]["mean"] or 0))
        for row in group["rows"]:
            row["pareto"] = row["rankable"] and not any(
                other["rankable"] and other["score"]["mean"] >= row["score"]["mean"] and
                (other["effort_p95"] or 0) <= (row["effort_p95"] or 0) and other["guide_words"] <= row["guide_words"] and
                (other["score"]["mean"] > row["score"]["mean"] or (other["effort_p95"] or 0) < (row["effort_p95"] or 0) or other["guide_words"] < row["guide_words"])
                for other in group["rows"] if other is not row)
    return {"groups": results, "failed_trials": failures, "author_comparisons": comparisons,
            "note": "Matched model comparisons average every independent trial, including invalid submissions as zero. Development model runs are previews; publication eligibility requires the declared protocol and no unresolved infrastructure failures. Work and guide size describe completed policies."}
