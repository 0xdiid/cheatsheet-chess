"""Grade every published sheet on fixed positions instead of whole games.

Usage: position_test.py WORK_DIR [RESULTS=docs/results.json]   (writes scripts/positions.json)

Three measures per sheet, each the share of positions it gets right:
  moves    390 positions from saved games; right = within 2% win probability of Stockfish's best move
  mates    forced mates in 1 to 4 from matetrack; right = the mate is still on, no slower
  endgame  200 king and rook endings from matetrack; right = a fastest mating move
Needs stockfish on the PATH and the saved games under runs/. matetrack is GPL, so it is downloaded, not kept here.
"""
import glob, json, math, random, re, statistics, sys, urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess, chess.engine

from chessbench.v13.baselines import baseline
from chessbench.v13.config import DEEP, DEFAULTS, SHALLOW
from chessbench.v13.policy import Constitution
from chessbench.v13.runtime import Interpreter

HERE = Path(__file__).parent
TIERS = {"standard": DEFAULTS, "shallow": SHALLOW, "deep": DEEP}
MATETRACK = "https://raw.githubusercontent.com/vondele/matetrack/master/"
FEN = r"(\S+ \S+ \S+ \S+) bm #(-?\d+);"


def win(cp): return 1 / (1 + math.exp(-0.00368208 * cp))


def phase(b):
    pieces = sum(1 for p in b.piece_map().values() if p.piece_type not in (chess.PAWN, chess.KING))
    return "endgame" if pieces <= 6 else "opening" if b.fullmove_number <= 10 else "middlegame"


def sample():
    """130 positions from each phase of the saved arena games, with the sheet to move."""
    rng = random.Random(5); files = sorted(glob.glob("runs/v1_6/models/*/*/trial-*/evaluation/games/*.json")); rng.shuffle(files)
    pool = {"opening": {}, "middlegame": {}, "endgame": {}}
    for f in files[:900]:
        g = json.load(open(f))
        if g["kind"] != "arena": continue
        b = chess.Board(); me = g["color"] == "white"
        for m in g["opening"]: b.push_uci(m)
        for i, u in enumerate(g["moves"]):
            if b.turn == me and rng.random() < .15 and len(list(b.legal_moves)) > 1:
                pool[phase(b)].setdefault(b.fen(), g["opening"] + g["moves"][:i])
            b.push_uci(u)
    return [{"line": line} for d in pool.values() for _, line in rng.sample(sorted(d.items()), 130)]


def replay(line):
    b = chess.Board()
    for m in line: b.push_uci(m)
    return b


def grade(pos):
    b = replay(pos["line"])
    with chess.engine.SimpleEngine.popen_uci("stockfish") as e:
        e.configure({"Threads": 1, "Hash": 64})
        info = e.analyse(b, chess.engine.Limit(depth=12), multipv=b.legal_moves.count())
    return {**pos, "moves": {i["pv"][0].uci(): i["score"].pov(b.turn).score(mate_score=3000) for i in info}}


def matetrack(work):
    for name in ("matetrack.epd", "KRvK1000.epd", "KRvK1000_multipv.epd"):
        if not (work / name).exists(): urllib.request.urlretrieve(MATETRACK + name, work / name)
    read = lambda name: [(m.group(1), int(m.group(2))) for l in open(work / name) if (m := re.match(FEN, l))]
    return dict(read("KRvK1000_multipv.epd")), random.Random(2).sample([(f, n) for f, n in read("KRvK1000.epd") if n > 0], 200), [(f, n) for f, n in read("matetrack.epd") if 0 < n <= 4]


def play(job):
    """One sheet's move in every position."""
    tier, path, work = job
    policy = baseline(path.split(":")[1]) if path.startswith("baseline:") else Constitution.model_validate(json.load(open(path)))
    move = lambda b: Interpreter(policy, TIERS[tier]).decide(b).move
    suite = json.load(open(work / "suite.json")); kids, rook, short = matetrack(work)
    moves = statistics.fmean(win(max(p["moves"].values())) - win(p["moves"].get(move(replay(p["line"])), min(p["moves"].values()))) <= .02 for p in suite)
    fastest = 0
    for fen, n in rook:
        b = chess.Board(fen + " 0 1"); b.push_uci(move(b))
        # The child is mated in n - 1 after a fastest move.
        fastest += b.is_checkmate() or kids.get(" ".join(b.fen(en_passant="fen").split()[:4])) == 1 - n
    return 100 * moves, 100 * fastest / len(rook), [(fen, n, move(chess.Board(fen + " 0 1"))) for fen, n in short]


def still_mate(item):
    fen, n, move = item; b = chess.Board(fen + " 0 1"); b.push_uci(move)
    if b.is_checkmate(): return True
    with chess.engine.SimpleEngine.popen_uci("stockfish") as e:
        s = e.analyse(b, chess.engine.Limit(depth=14))["score"].pov(not b.turn)
    return s.is_mate() and 0 < s.mate() <= n


if __name__ == "__main__":
    work = Path(sys.argv[1]); work.mkdir(parents=True, exist_ok=True)
    results = json.load(open(sys.argv[2] if len(sys.argv) > 2 else "docs/results.json"))
    jobs = [("reference", t, f"baseline:{'principles' if t == 'shallow' else 'reference'}") for t in TIERS]
    for tier, key in (("standard", "models"), ("shallow", "shallow"), ("deep", "deep")):
        jobs += [(m["model"], tier, "docs/" + t["sheet"].replace(".html", ".json")) for m in results[key] for t in m["trials"] if t["sheet"]]
    with ProcessPoolExecutor(8) as pool:
        if not (work / "suite.json").exists():
            (work / "suite.json").write_text(json.dumps(list(pool.map(grade, sample(), chunksize=4))))
        matetrack(work)
        played = list(pool.map(play, [(tier, path, work) for _, tier, path in jobs]))
        asked = sorted({x for *_, short in played for x in short})
        kept = dict(zip(asked, pool.map(still_mate, asked, chunksize=8)))
    out = {}
    for (model, tier, _), (moves, endgame, short) in zip(jobs, played):
        out.setdefault(model, {}).setdefault(tier, []).append((moves, 100 * statistics.fmean(kept[x] for x in short), endgame))
    out = {m: {t: dict(zip(("moves", "mates", "endgame"), (round(statistics.fmean(c), 1) for c in zip(*v)))) for t, v in tiers.items()} for m, tiers in out.items()}
    (HERE / "positions.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    print(len(jobs), "sheets graded ->", HERE / "positions.json")
