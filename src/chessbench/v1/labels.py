"""Frozen root-MultiPV labels. Raw scores and mate categories are preserved."""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import chess
import chess.engine

from .datasets import Suite
from .records import digest, file_hash, write_json

LABEL_VERSION = "root-multipv-1"


def score_key(value: dict):
    if value.get("mate") is not None:
        mate = value["mate"]
        return (2, -mate) if mate > 0 else (0, -mate)
    return 1, value["cp"]


def regret(best: dict, chosen: dict) -> dict:
    best_mate, chosen_mate = best.get("mate"), chosen.get("mate")
    missed_mate = best_mate is not None and best_mate > 0 and not (chosen_mate is not None and chosen_mate > 0)
    allowed_mate = chosen_mate is not None and chosen_mate <= 0 and not (best_mate is not None and best_mate <= 0)
    if best_mate is not None or chosen_mate is not None:
        # Keep mate separate from centipawns. Equal outcome classes count as
        # acceptable; mate distance is retained in labels rather than a fake cp.
        acceptable = score_key(chosen)[0] == score_key(best)[0]
        raw = None
        loss = 0 if acceptable else 1000
    else:
        raw = max(0, best["cp"] - chosen["cp"])
        loss, acceptable = min(1000, raw), raw <= 20
    return {"loss_cp": loss, "raw_loss_cp": raw, "acceptable": acceptable,
            "missed_forced_mate": missed_mate, "allowed_forced_mate": allowed_mate,
            "blunder": missed_mate or allowed_mate or (raw is not None and raw >= 200)}


def label_suite(suite: Suite, engine_path: str, *, nodes=20000, verify_nodes=40000,
                out: Path, options=None) -> dict:
    if nodes < 1 or verify_nodes <= nodes:
        raise ValueError("verification budget must exceed the positive initial node budget")
    binary = shutil.which(engine_path)
    if binary is None:
        raise FileNotFoundError(f"engine not found: {engine_path}")
    settings = {"Threads": 1, "Hash": 32, **(options or {})}
    if settings.get("UCI_LimitStrength") or settings.get("Skill Level", 20) != 20:
        raise ValueError("labels require a full-strength engine")
    with chess.engine.SimpleEngine.popen_uci(binary) as engine:
        if "UCI_ShowWDL" in engine.options:
            settings.setdefault("UCI_ShowWDL", True)
        engine.configure(settings)
        spec = {"label_version": LABEL_VERSION, "suite_sha256": digest(suite.model_dump()),
                "engine_sha256": file_hash(Path(binary)), "engine": engine.id,
                "options": settings, "nodes": nodes, "verify_nodes": verify_nodes,
                "protocol": "all legal moves at one root; fresh game/hash per pass; raw scores from mover perspective"}
        if Path(out).exists():
            existing = json.loads(Path(out).read_text())
            if existing.get("spec") != spec:
                raise ValueError("label artifact mismatch; use a new output path")
            validate_labels(suite, existing)
            return existing
        labels = {}
        for position in suite.positions:
            board = position.board()
            passes = []
            legal = {m.uci() for m in board.legal_moves}
            for budget in (nodes, verify_nodes):
                if "Clear Hash" in engine.options:
                    engine.configure({"Clear Hash": None})
                lines = engine.analyse(board, chess.engine.Limit(nodes=budget),
                                       multipv=len(legal), game=object())
                scores = {}
                for line in lines:
                    if not line.get("pv"):
                        continue
                    score = line["score"].pov(board.turn)
                    wdl = line["wdl"].pov(board.turn) if "wdl" in line else None
                    scores[line["pv"][0].uci()] = {"cp": score.score(), "mate": score.mate(),
                                                  "engine_wdl": {"wins": wdl.wins, "draws": wdl.draws, "losses": wdl.losses} if wdl else None}
                if set(scores) != legal:
                    raise RuntimeError(f"engine did not label every legal move in {position.id}; increase node budget")
                passes.append(scores)
            low, high = passes
            best_low, best_high = max(low.values(), key=score_key), max(high.values(), key=score_key)
            moves = {}
            for move, value in high.items():
                current, prior = regret(best_high, value), regret(best_low, low[move])
                moves[move] = {**value, **current,
                               "unstable": current["acceptable"] != prior["acceptable"] or current["blunder"] != prior["blunder"]}
            labels[position.id] = {"moves": moves, "first_pass": low,
                                   "best_moves": [m for m, s in high.items() if score_key(s) == score_key(best_high)],
                                   "random_accuracy": sum(v["acceptable"] for v in moves.values()) / len(moves)}
        artifact = {"spec": spec, "positions": labels}
        artifact["content_sha256"] = digest(artifact)
        write_json(out, artifact)
        return artifact


def validate_labels(suite: Suite, labels: dict):
    body = {k: v for k, v in labels.items() if k != "content_sha256"}
    if labels.get("content_sha256") != digest(body):
        raise ValueError("label artifact checksum mismatch")
    if labels.get("spec", {}).get("suite_sha256") != digest(suite.model_dump()):
        raise ValueError("labels belong to a different suite")
    if labels["spec"].get("label_version") != LABEL_VERSION:
        raise ValueError("unsupported label protocol")
    if set(labels["positions"]) != {p.id for p in suite.positions}:
        raise ValueError("labels do not cover exactly the suite")
    for p in suite.positions:
        if set(labels["positions"][p.id]["moves"]) != {m.uci() for m in p.board().legal_moves}:
            raise ValueError(f"incomplete move labels for {p.id}")


def challenge_subset(suite: Suite, labels: dict, out: Path, *, gap_cp=80) -> Suite:
    validate_labels(suite, labels)
    kept = []
    for p in suite.positions:
        values = sorted(labels["positions"][p.id]["moves"].values(), key=score_key, reverse=True)
        if len(values) >= 5 and regret(values[0], values[4])["loss_cp"] >= gap_cp:
            kept.append(p)
    result = Suite(split="challenge", source_kind=suite.source_kind, positions=kept,
                   provenance={**suite.provenance, "derived_from_split": suite.split,
                               "parent_sha256": digest(suite.model_dump()), "fifth_move_gap_cp": gap_cp})
    write_json(out, result.model_dump())
    return result
