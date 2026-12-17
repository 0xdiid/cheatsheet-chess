"""Round-robin between saved constitutions. Usage: tournament.py RUNS_DIR OUT_DIR [model-substring ...]"""
import glob, itertools, json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess, chess.pgn

from chessbench.v13 import fixtures
from chessbench.v13.baselines import baseline
from chessbench.v13.benchmark import outcome
from chessbench.v13.config import DEFAULTS
from chessbench.v13.policy import load
from chessbench.v13.runtime import Interpreter


def entrants(runs, only):
    """Each model fields every valid constitution it authored, tagged with its trial number; the two published baselines are anchors."""
    teams = {}
    for f in sorted(glob.glob(f"{runs}/models/*/*/trial-*/result.json")):
        r = json.load(open(f))
        if r["score"] and (not only or any(s in r["model"] for s in only)):
            teams.setdefault(r["model"], []).append((r["trial"], load(Path(f).parent / "author/selected/constitution.json")))
    return {**teams, "baseline:reference": [(1, baseline("reference"))], "baseline:principles": [(1, baseline("principles"))]}


def play(job):
    white, black, opening, (ws, wp), (bs, bp) = job
    board = chess.Board()
    for move in opening.split(): board.push_uci(move)
    sides = {chess.WHITE: Interpreter(wp, DEFAULTS), chess.BLACK: Interpreter(bp, DEFAULTS)}
    result, why = "1/2-1/2", "move_limit"
    for _ in range(DEFAULTS.max_plies):
        ended = outcome(board)
        if ended is not None:
            result, why = ended.result(), ended.termination.name.lower()
            break
        move = sides[board.turn].decide(board).move
        if move is None:  # no playable move from the procedure: forfeit
            result, why = ("0-1" if board.turn else "1-0"), "forfeit"
            break
        board.push_uci(move)
    game = chess.pgn.Game.from_board(board)
    game.headers.update({"Event": "Cheat Sheet Open", "White": white, "Black": black, "Result": result, "Termination": why,
                         "WhiteSheet": str(ws), "BlackSheet": str(bs)})
    values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
    material = sum(v * (len(board.pieces(p, chess.WHITE)) - len(board.pieces(p, chess.BLACK))) for p, v in values.items())
    return {"white": white, "black": black, "white_sheet": ws, "black_sheet": bs, "opening": opening, "result": result, "termination": why,
            "plies": len(board.move_stack), "white_material_lead": material, "pgn": str(game)}


def match(a, b, games):
    """One pairing. Game points decide it; a level match goes to wins, then material left in the drawn games."""
    side = {a: {"points": 0, "wins": 0, "drawn_material": 0}, b: {"points": 0, "wins": 0, "drawn_material": 0}}
    for g in games:
        if g["result"] == "1/2-1/2":
            for n, sign in ((g["white"], 1), (g["black"], -1)):
                side[n]["points"] += 1; side[n]["drawn_material"] += sign * g["white_material_lead"]
        else:
            winner = g["white"] if g["result"] == "1-0" else g["black"]
            side[winner]["points"] += 3; side[winner]["wins"] += 1
    winner, decided_by = None, "drawn"
    for key in ("points", "wins", "drawn_material"):
        if side[a][key] != side[b][key]:
            winner, decided_by = max((a, b), key=lambda n: side[n][key]), key
            break
    return {"players": [a, b], "games": len(games), "score": side, "winner": winner, "decided_by": decided_by}


def main(runs, out, *only):
    out = Path(out); (out / "matches").mkdir(parents=True, exist_ok=True)
    field, openings = entrants(runs, only), fixtures.OPENINGS["test"]
    # Every constitution meets every opposing constitution over four openings, both colours.
    jobs = [(a, b, openings[(4 * (3 * i + j) + k) % len(openings)], wp, bp)
            for a, b in itertools.permutations(field, 2)
            for i, wp in enumerate(field[a]) for j, bp in enumerate(field[b]) for k in range(4)]
    with ProcessPoolExecutor() as pool:
        games = list(pool.map(play, jobs, chunksize=8))
    table = {n: {"name": n, "sheets": len(field[n]), "match_points": 0, "matches_won": 0, "matches_drawn": 0, "matches_lost": 0,
                 "game_points": 0, "games": 0} for n in field}
    matches = []
    for a, b in itertools.combinations(field, 2):
        played = [g for g in games if {g["white"], g["black"]} == {a, b}]
        m = match(a, b, played)
        m["pgn"] = "matches/" + f"{a}-vs-{b}".replace("/", "--").replace(":", "-") + ".pgn"
        (out / m["pgn"]).write_text("\n\n".join(g["pgn"] for g in played) + "\n")
        matches.append(m)
        for n in (a, b):
            r = table[n]
            r["games"] += len(played); r["game_points"] += m["score"][n]["points"]
            kind = "matches_drawn" if m["winner"] is None else "matches_won" if m["winner"] == n else "matches_lost"
            r[kind] += 1; r["match_points"] += {"matches_won": 1, "matches_drawn": .5, "matches_lost": 0}[kind]
    for r in table.values(): r["game_percent"] = round(100 * r["game_points"] / (3 * r["games"]), 1)
    # Standings ties go to the share of game points.
    standings = sorted(table.values(), key=lambda r: (-r["match_points"], -r["game_percent"]))
    assert sum(r["match_points"] for r in standings) == len(matches) and sum(m["games"] for m in matches) == len(games)
    (out / "tournament.json").write_text(json.dumps({
        "scoring": "Games: 3 win, 1 draw, 0 loss. A match goes to game points, then wins, then material left in drawn games. "
                   "Standings: 1 per match won, 0.5 per drawn match, ties by share of game points.",
        "standings": standings, "matches": matches, "games": [{k: v for k, v in g.items() if k != "pgn"} for g in games]}, indent=1))
    for r in standings:
        print(f"{r['name']:42} {r['match_points']:4.1f}  matches +{r['matches_won']} ={r['matches_drawn']} -{r['matches_lost']}  games {r['game_percent']:5.1f}%  ({r['sheets']} sheets)")
    for m in matches:
        a, b = m["players"]
        print(f"  {a} {m['score'][a]['points']} : {m['score'][b]['points']} {b}  -> {m['winner'] or 'drawn'} ({m['decided_by']})")


if __name__ == "__main__":
    main(*sys.argv[1:])
