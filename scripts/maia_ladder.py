"""Estimate a rating for each saved constitution by playing Maia. Usage: maia_ladder.py RUNS_DIR WEIGHTS_DIR OUT.json LEVELS [model-substring ...]

LEVELS is comma separated, for example 1100,1500,1900. Needs lc0 on PATH and maia-LEVEL.pb.gz files in WEIGHTS_DIR.
Maia plays its single most likely move (one node), so every game is reproducible.
"""
import glob, json, math, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess, chess.engine

from chessbench.v13 import fixtures
from chessbench.v13.baselines import baseline
from chessbench.v13.benchmark import outcome
from chessbench.v13.config import DEFAULTS
from chessbench.v13.policy import load
from chessbench.v13.runtime import Interpreter

def play(job):
    name, policy, level, weights, opening, sheet_is_white = job
    # One engine per game: a cached engine keeps its worker process from exiting.
    with chess.engine.SimpleEngine.popen_uci(["lc0", f"--weights={weights}", "--threads=1", "--backend=eigen"]) as maia:
        return {"name": name, "level": level, "white": sheet_is_white, "opening": opening, **against(maia, policy, opening, sheet_is_white)}


def against(maia, policy, opening, sheet_is_white):
    board, sheet = chess.Board(), Interpreter(policy, DEFAULTS)
    for move in opening.split(): board.push_uci(move)
    score, why = .5, "move_limit"
    for _ in range(DEFAULTS.max_plies):
        ended = outcome(board)
        if ended is not None:
            score, why = (.5 if ended.winner is None else float(ended.winner == sheet_is_white)), ended.termination.name.lower()
            break
        if board.turn == sheet_is_white:
            move = sheet.decide(board).move
            if move is None:
                score, why = 0, "forfeit"
                break
            board.push_uci(move)
        else:
            board.push(maia.play(board, chess.engine.Limit(nodes=1)).move)
    return {"score": score, "termination": why, "plies": len(board.move_stack)}


def fit(results):
    """Maximum-likelihood rating from (anchor rating, score) pairs; None when every game went the same way."""
    total = sum(s for _, s in results)
    if total in (0, len(results)): return None, None
    expect = lambda r: [1 / (1 + 10 ** ((a - r) / 400)) for a, _ in results]
    low, high = -1000, 4000
    for _ in range(60):
        mid = (low + high) / 2
        low, high = (mid, high) if sum(expect(mid)) < total else (low, mid)
    information = sum(e * (1 - e) for e in expect(low)) * (math.log(10) / 400) ** 2
    return round(low), round(1.96 / math.sqrt(information))


def main(runs, weights_dir, out, levels, *only):
    levels = [int(x) for x in levels.split(",")]
    field = {"baseline:reference #1": baseline("reference"), "baseline:principles #1": baseline("principles")}
    for f in sorted(glob.glob(f"{runs}/models/*/*/trial-*/result.json")):
        r = json.load(open(f))
        if r["score"]: field[f"{r['model']} #{r['trial']}"] = load(Path(f).parent / "author/selected/constitution.json")
    if only: field = {k: v for k, v in field.items() if any(s in k for s in only)}
    jobs = [(name, policy, level, str(Path(weights_dir) / f"maia-{level}.pb.gz"), opening, white)
            for name, policy in field.items() for level in levels for opening in fixtures.OPENINGS["test"] for white in (True, False)]
    with ProcessPoolExecutor() as pool:
        games = list(pool.map(play, jobs, chunksize=4))
    rows = []
    for name in field:
        mine = [g for g in games if g["name"] == name]
        rating, margin = fit([(g["level"], g["score"]) for g in mine])
        rows.append({"name": name, "rating": rating, "margin": margin, "games": len(mine),
                     "by_level": {level: sum(g["score"] for g in mine if g["level"] == level) / (len(mine) / len(levels)) for level in levels}})
    rows.sort(key=lambda r: -(r["rating"] if r["rating"] is not None else -9999))
    Path(out).write_text(json.dumps({"levels": levels, "sheets": rows, "games": games}, indent=1))
    for r in rows:
        rating = f"{r['rating']:5} ±{r['margin']}" if r["rating"] is not None else "   no estimate"
        print(f"{r['name']:46} {rating:14}  " + "  ".join(f"{level}: {share:4.0%}" for level, share in r["by_level"].items()))


if __name__ == "__main__":
    assert fit([(1500, 1), (1500, 0)] * 8)[0] == 1500
    main(*sys.argv[1:])
