"""Build the static results site. Usage: build_site.py COMPARISON.json TOURNAMENT_DIR [OUT_DIR=docs]"""
import html, io, json, math, re, shutil, statistics, sys
from pathlib import Path

import chess, chess.pgn

from chessbench.v13.baselines import baseline
from chessbench.v13.config import DEFAULTS
from chessbench.v13.policy import load
from chessbench.v13.runtime import Interpreter

HERE = Path(__file__).parent
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
GLYPHS = {chess.KING: "♚", chess.QUEEN: "♛", chess.ROOK: "♜", chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}
ENDINGS = {"checkmate": "checkmate", "threefold_repetition": "repetition", "fifty_moves": "the 50-move rule", "move_limit": "the move limit",
           "insufficient_material": "bare kings", "stalemate": "stalemate", "forfeit": "no playable move"}
esc = html.escape


def slug(name): return re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-")


def short(name): return re.sub(r"^[^/]+/|:free$", "", name.replace("baseline:", "hand-written "))


def page(title, body, depth=1):
    up = "../" * depth
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{esc(title)} | Cheat Sheet</title><link rel=preconnect href=https://fonts.googleapis.com>"
            f"<link href='https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,500;12..96,800&family=Atkinson+Hyperlegible+Next:wght@400;700&display=swap' rel=stylesheet>"
            f"<link rel=icon href=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>♞</text></svg>\">"
            f"<link rel=stylesheet href={up}sheet.css><nav class=crumbs><a href={up}index.html>Cheat Sheet</a> <a href={up}tiers.html>Tiers</a> "
            f"<a href={up}tournament.html>Tournament</a> <a href={up}games/index.html>Featured games</a></nav><main class=doc>{body}</main></html>")


def inline(text): return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text))


def sheet_page(entry, policy, usage, games):
    """One cheat sheet: its rules as a ladder, with how often each rule chose the move in the benchmark games."""
    blocks = [b.strip() for b in entry["card"].split("\n\n") if b.strip()]
    rules = {int(m[1]): (m[2], m[3]) for b in blocks if (m := re.match(r"(\d+)\. \*\*(.+?)\.\*\* (.*)", b, re.S))}
    total = sum(usage.values()) or 1
    depth = {c.id: c for c in policy.calculations}
    rows = []
    for i, rule in enumerate(policy.rules, 1):
        name, text = rules.get(i, (rule.name, ""))
        share = usage.get(rule.id, 0) / total
        looks = f"<span class=looks>Looks {depth[rule.calculation].depth} plies ahead</span>" if rule.calculation in depth else ""
        rows.append(f"<li><div class=rule><h3>{esc(name)}</h3>{looks}<p>{inline(' '.join(text.split()))}</p></div>"
                    f"<div class=use><b>{share:.0%}</b><span>of moves</span><i style='width:{max(share * 100, .5):.1f}%'></i></div></li>")
    none = usage.get("fallback", 0) / total
    rest = [b for b in blocks if not re.match(r"\d+\. |# ", b)]
    others = [e for e in entry["siblings"] if e["sheet"] and e["trial"] != entry["trial"]]
    fine = "".join("<ul class=fine>" + "".join(f"<li>{inline(l[2:])}</li>" for l in b.splitlines()) + "</ul>" if b.startswith("- ")
                   else f"<p class=fine>{inline(b)}</p>" for b in rest)
    body = (f"<p class=meta>Written by <b>{esc(entry['model'])}</b>, attempt {entry['trial']} of 3{TIER_NOTES.get(entry["tier"], "")}</p><h1>{esc(policy.name)}</h1>"
            f"<dl class=facts><div><dt>Benchmark score</dt><dd>{entry['score']:.1f}</dd></div>"
            + "".join(f"<div><dt>{label}</dt><dd>{entry['components'][k]:.0%}</dd></div>" for k, label in
                      (("arena", "Games"), ("conversion", "Winning endgames"), ("tactics", "Tactics")))
            + f"<div><dt>Length</dt><dd>{len(entry['card'].split())} words</dd></div></dl>"
            f"<h2>The rules, in order</h2><p class=about>The player starts at the top every move and stops at the first rule that offers a move. "
            f"The bars show which rule ended up choosing the move across this sheet's {total:,} benchmark moves.</p>"
            f"<ol class=ladder>{''.join(rows)}</ol>"
            + (f"<p class=about>No rule offered a move on {none:.1%} of moves, and the player took the first legal one.</p>" if none else "")
            + (f"<h2>Featured games this sheet played</h2><ul class=links>" + "".join(
                f"<li><a href=../{g['page']}>{esc(short(g['white']))} against {esc(short(g['black']))}</a>: {esc(g['tag'].lower())}, {g['result']}</li>" for g in games) + "</ul>" if games else "")
            + f"<h2>The fine print</h2><p class=about>The rest of the sheet as written: how to read it, the concepts it defines, and how its look-ahead works.</p>{fine}"
            + "<h2>More</h2><ul class=links>"
            + "".join(f"<li><a href=../{e['sheet']}>Attempt {e['trial']} by the same model</a> ({e['score']:.1f})</li>" for e in others)
            + f"<li><a href=../{entry['sheet'].replace('.html', '.json')}>This sheet as machine-readable JSON</a></li></ul>")
    return page(f"{policy.name}, by {short(entry['model'])}", body)


def board_html(board, move):
    cells = []
    for rank in range(7, -1, -1):
        for file in range(8):
            sq = chess.square(file, rank)
            piece = board.piece_at(sq)
            mark = " hl" if move and sq in (move.from_square, move.to_square) else ""
            glyph = f"<span class={'w' if piece.color else 'b'}>{GLYPHS[piece.piece_type]}︎</span>" if piece else ""
            cells.append(f"<div class='sq {'d' if (file + rank) % 2 == 0 else 'l'}{mark}'>{glyph}</div>")
    return f"<div class=board role=img aria-label='Chess position: {esc(board.board_fen())}'>{''.join(cells)}</div>"


def story(game):
    """Score one game for interest, name what happened, and pick the plies worth showing. Material is from the winner's side (White's in a draw)."""
    board, leads = game.board(), []
    for move in game.mainline_moves():
        board.push(move)
        leads.append(sum(v * (len(board.pieces(p, chess.WHITE)) - len(board.pieces(p, chess.BLACK))) for p, v in VALUES.items()))
    result = game.headers["Result"]
    sign = -1 if result == "0-1" else 1
    mine = [sign * x for x in leads]
    # A lead counts only if it holds for four plies, so a trade in progress is not read as a deficit.
    held = [min(w, key=abs) if all(x > 0 for x in w) or all(x < 0 for x in w) else 0 for w in (mine[i:i + 4] for i in range(max(len(mine) - 3, 0)))]
    sides = [x for x in ((h >= 2) - (h <= -2) for h in held) if x]
    swings = sum(a != b for a, b in zip(sides, sides[1:]))
    deficit, final, moves, decisive = max([-h for h in held] + [0]), mine[-1] if mine else 0, (len(mine) + 1) // 2, result != "1/2-1/2"
    before = mine[-13] if len(mine) > 12 else 0  # six moves from the end
    if decisive and final <= -3 and before >= -1:
        tag, line = "Sacrifice", f"gave up {before - final} points of material in the last six moves and won"
    elif decisive and final <= -3: tag, line = "Swindle", f"won while {-final} points of material behind"
    elif decisive and deficit >= 3: tag, line = "Comeback", f"won after being {deficit} points of material behind"
    elif swings >= 3: tag, line = "Seesaw", f"the material lead changed hands {swings} times"
    elif moves >= 60: tag, line = "Marathon", f"{moves} moves"
    elif decisive: tag, line = "Win", f"decided in {moves} moves"
    else: tag, line = "Draw", f"drawn in {moves} moves"
    interest = 10 * decisive + 8 * (tag == "Sacrifice") + 2 * min(deficit, 9) * decisive + 1.5 * swings + min(moves, 100) / 20
    low = min(range(len(held)), key=held.__getitem__) if held and min(held) <= -2 else None
    # Up to three plies to show: the winner's low point, the start of the finish, and the last move.
    moments = [(low, "The low point")] if low is not None and low < len(mine) - 8 else []
    if tag == "Sacrifice": moments = [(len(mine) - 13, "Before the sacrifice")]
    if len(mine) > 8: moments.append((len(mine) - 7, "Three moves from the end"))
    if mine: moments.append((len(mine) - 1, "The final position"))
    h = game.headers
    return {"interest": round(interest, 2), "tag": tag, "line": line, "white": h["White"], "black": h["Black"],
            "white_sheet": int(h["WhiteSheet"]), "black_sheet": int(h["BlackSheet"]), "result": result, "ended": h["Termination"], "moves": moves,
            "movetext": game.accept(chess.pgn.StringExporter(headers=False, columns=None)).rsplit(" ", 1)[0],
            "moments": moments, "leads": leads}


def featured(pgn_text):
    games, stream = [], io.StringIO(pgn_text)
    while (game := chess.pgn.read_game(stream)) is not None: games.append((story(game), game))
    return max(games, key=lambda g: g[0]["interest"])


def game_page(g, game, sheets):
    """A featured game: the key positions, each with the rule that chose the move."""
    players = {chess.WHITE: (g["white"], g["white_sheet"]), chess.BLACK: (g["black"], g["black_sheet"])}

    def credit(colour):
        model, number = players[colour]
        link = sheets[model, number][1]
        return f"<a href=../{link}>{esc(short(model))}, sheet {number}</a>" if link else esc(short(model))

    board, figures, wanted = game.board(), [], dict(g["moments"])
    for ply, move in enumerate(game.mainline_moves()):
        if ply in wanted:
            policy = sheets[players[board.turn]][0]
            decision = Interpreter(policy, DEFAULTS).decide(board)
            names = {r.id: (i, r.name) for i, r in enumerate(policy.rules, 1)}
            if decision.move == move.uci() and decision.rule in names:
                why = f"Chosen by rule {names[decision.rule][0]}, <b>{esc(names[decision.rule][1])}</b>, of {credit(board.turn)}."
            else:
                why = f"No rule of {credit(board.turn)} offered a move, so the player took the first legal one."
            san, lead, colour = board.san(move), g["leads"][ply], "White" if board.turn else "Black"
            board.push(move)
            balance = "Material is level." if not lead else f"{'White' if lead > 0 else 'Black'} is {abs(lead)} {'point' if abs(lead) == 1 else 'points'} of material ahead."
            figures.append(f"<figure>{board_html(board, move)}<figcaption><h3>{wanted[ply]}</h3>"
                           f"<p>Move {ply // 2 + 1}, {colour} plays <b>{esc(san)}</b>. {why}</p><p>{balance}</p></figcaption></figure>")
        else:
            board.push(move)
    subject = "Game" if g["result"] == "1/2-1/2" else "White" if g["result"] == "1-0" else "Black"
    lichess = "https://lichess.org/analysis/pgn/" + re.sub(r"\s+", "_", g["movetext"]).replace("+", "%2B").replace("#", "%23")
    body = (f"<p class=meta><b class='tag {g['tag'].lower()}'>{g['tag']}</b> The Cheat Sheet Open</p>"
            f"<h1>{esc(short(g['white']))} against {esc(short(g['black']))}</h1>"
            f"<p class=about>{subject} {esc(g['line'])}. The game ended {g['result'].replace('1/2-1/2', 'in a draw')} after {g['moves']} moves, by {ENDINGS.get(g['ended'], g['ended'])}. "
            f"White followed {credit(chess.WHITE)}; Black followed {credit(chess.BLACK)}.</p>"
            f"<div class=moments>{''.join(figures)}</div>"
            f"<h2>All the moves</h2><p class=moves>{esc(g['movetext'])}</p>"
            f"<ul class=links><li><a href='{lichess}' target=_blank rel=noopener>Replay the game on Lichess</a></li>"
            f"<li><a href=../{g['match_pgn']} download>Download every game of this match</a></li></ul>")
    return page(f"{short(g['white'])} against {short(g['black'])}", body)


def knockout(seeds, matches):
    """A seeded single-elimination bracket read off the round-robin: each tie is the match those two already played."""
    if len(seeds) & (len(seeds) - 1): return []
    order = [1]
    while len(order) < len(seeds): order = [x for s in order for x in (s, 2 * len(order) + 1 - s)]
    alive, rounds = [seeds[i - 1] for i in order], []
    while len(alive) > 1:
        ties = []
        for a, b in zip(alive[::2], alive[1::2]):
            m = next(m for m in matches if set(m["players"]) == {a, b})
            # A drawn match sends the higher seed through.
            winner = m["winner"] or min(a, b, key=seeds.index)
            ties.append({"players": [{"name": n, "seed": seeds.index(n) + 1, "points": m["score"][n]["points"]} for n in (a, b)],
                         "winner": winner, "decided_by": m["decided_by"], "page": m["featured"]["page"]})
        rounds.append(ties)
        alive = [t["winner"] for t in ties]
    return rounds


TIER_NOTES = {"shallow-": ", shallow tier (300 words, no look-ahead)", "deep-": ", deep tier (2,000 words, wider look-ahead)"}


def main(comparison, tournament, out="docs", shallow=None, deep=None):
    out, tournament = Path(out), Path(tournament)
    report = json.loads(Path(comparison).read_text())
    for folder in ("sheets", "matches", "games"):
        shutil.rmtree(out / folder, ignore_errors=True); (out / folder).mkdir(parents=True)
    entries = []
    sheets = {(f"baseline:{n}", 1): (baseline(n), None) for n in ("reference", "principles")}

    def gather(report, tier=""):
        models = []
        for row in report["results"]:
            trials = []
            for path in map(Path, row["paths"]):
                result = json.loads((path / "result.json").read_text())
                card, link = path / "author/selected/guide.md", None
                if result["score"] and card.exists():
                    link = f"sheets/{tier}{slug(row['model'])}-{result['trial']}.html"
                    policy = load(card.with_name("constitution.json"))
                    if not tier: sheets[row["model"], result["trial"]] = (policy, link)
                    shutil.copy(card.with_name("constitution.json"), out / link.replace(".html", ".json"))
                    run = json.loads((path / "evaluation/report.json").read_text())
                    entries.append(({"model": row["model"], "trial": result["trial"], "score": result["score"], "sheet": link, "card": card.read_text(),
                                     "components": result["components"], "siblings": trials, "tier": tier}, policy, run["execution"]["rule_usage"]))
                trials.append({"trial": result["trial"], "score": result["score"], "sheet": link})
            models.append({"model": row["model"], "score": row["score"], "spread": row["spread"], "cost": row["known_cost"],
                           "trials": trials, **{k: row["components"][k] for k in ("arena", "conversion", "tactics")}})
        return sorted(models, key=lambda m: -m["score"])

    models = gather(report)
    extra = {name: json.loads(Path(path).read_text()) for name, path in (("shallow", shallow), ("deep", deep)) if path}
    tiers = {name: gather(r, name + "-") for name, r in extra.items()}
    standard = {m["model"]: m["score"] for m in models}
    for rows in tiers.values():
        for m in rows: m["standard"] = standard.get(m["model"])
    index = json.loads((HERE / "external.json").read_text())["intelligence_index"]
    by_tier = {"standard": {m["model"]: m for m in models}, **{name: {m["model"]: m for m in rows} for name, rows in tiers.items()}}
    # Position test: share of fixed positions a model's sheets get right (scripts/position_test.py).
    positions, parts = json.loads((HERE / "positions.json").read_text()), ("moves", "mates", "endgame")
    graded = lambda name, tier: {**positions[name][tier], "positions": statistics.fmean(positions[name][tier].values())} if tier in positions.get(name, {}) else {}
    for tier, rows in by_tier.items():
        for name, m in rows.items(): m.update(graded(name, tier))
    blend = lambda games, pos: 0.75 * games + 0.25 * pos
    overall = []
    for m in models:
        mine = {name: rows[m["model"]] for name, rows in by_tier.items() if m["model"] in rows}
        # Overall needs every tier; a model missing one is listed unranked.
        full = len(mine) == len(by_tier) and all("positions" in t for t in mine.values())
        row = {"model": m["model"], "score": None, "cost": sum(t["cost"] for t in mine.values()), **{name: t["score"] for name, t in mine.items()}}
        if full:
            row.update(games=statistics.fmean(t["score"] for t in mine.values()), **{k: statistics.fmean(t[k] for t in mine.values()) for k in (*parts, "positions")})
            row["score"] = blend(row["games"], row["positions"])
        overall.append(row)
    for rows in (*by_tier.values(), {m["model"]: m for m in overall}):
        for name, m in rows.items(): m["index"] = index.get(name)
    overall.sort(key=lambda m: -(m["score"] or 0))
    # For the money: overall score minus what that cost usually buys (line fitted on log cost; free models are left out).
    paid = [m for m in overall if m["score"] is not None and m["cost"] > 0]
    if len(paid) > 2:
        slope, base = statistics.linear_regression([math.log2(m["cost"]) for m in paid], [m["score"] for m in paid])
        for m in paid: m["value"] = m["score"] - (base + slope * math.log2(m["cost"]))
    played, finals = json.loads((tournament / "tournament.json").read_text()), {}
    for match in played["matches"]:
        shutil.copy(tournament / match["pgn"], out / match["pgn"])
        g, game = featured((tournament / match["pgn"]).read_text())
        g["page"], g["match_pgn"] = "games/" + Path(match["pgn"]).stem + ".html", match["pgn"]
        (out / g["page"]).write_text(game_page(g, game, sheets))
        finals[g["page"]] = game.end()
        match["featured"] = {k: v for k, v in g.items() if k not in ("moments", "leads")}
    picks = sorted((m["featured"] for m in played["matches"]), key=lambda g: -g["interest"])
    for entry, policy, usage in entries:
        me = (entry["model"], entry["trial"])
        mine = [] if entry["tier"] else [g for g in picks if me in ((g["white"], g["white_sheet"]), (g["black"], g["black_sheet"]))]
        (out / entry["sheet"]).write_text(sheet_page(entry, policy, usage, mine[:8]))
    rows = "".join(f"<tr><td><b class='tag {g['tag'].lower()}'>{g['tag']}</b></td><td><a href=../{g['page']}>{esc(short(g['white']))} against {esc(short(g['black']))}</a></td>"
                   f"<td class=num>{g['result'].replace('1/2-1/2', '&frac12;-&frac12;')}</td><td>{'Black' if g['result'] == '0-1' else 'White' if g['result'] == '1-0' else 'Game'} {esc(g['line'])}</td></tr>" for g in picks)
    (out / "games/index.html").write_text(page("Featured games", f"<h1>Featured games</h1><p class=about>One game from each of the {len(picks)} pairings in the tournament, "
                                               "picked by a fixed rule that favours wins from behind, late sacrifices, swings in material and long fights. "
                                               "Material is counted in pawns: knight and bishop 3, rook 5, queen 9.</p>"
                                               f"<div class=scroll><table class=games><thead><tr><th></th><th>Game</th><th class=num>Result</th><th>What happened</th></tr></thead><tbody>{rows}</tbody></table></div>"))
    top = picks[0]
    hero = {"board": board_html(finals[top["page"]].board(), finals[top["page"]].move), "page": top["page"],
            "caption": f"{short(top['black'] if top['result'] == '0-1' else top['white'])} mates {short(top['white'] if top['result'] == '0-1' else top['black'])} on move {top['moves']}"}
    ranked = [m["model"] for m in sorted(models, key=lambda m: -m["score"])]
    data = {"hero": hero, "knockout": knockout(ranked[:1 << (len(ranked).bit_length() - 1)], played["matches"]), "protocol": report["version"], "reference_score": report["reference_score"],
            "models": sorted(models, key=lambda m: -m["score"]), "scoring": played["scoring"],
            **{k: v for name in ("shallow", "deep") for k, v in ((name, tiers.get(name, [])), (name + "_reference", extra[name]["reference_score"] if name in extra else None))},
            "overall": overall, "reference_positions": {t: graded("reference", t).get("positions") for t in ("standard", "shallow", "deep")}, "standings": played["standings"], "matches": played["matches"], "games": len(played["games"])}
    (out / "results.json").write_text(json.dumps(data, indent=1))
    # ponytail: every page carries the full data; split it if page weight matters.
    filled = (HERE / "site_template.html").read_text().replace("/*DATA*/", json.dumps(data).replace("</", "<\\/"))
    for name, title in (("index", "Cheat Sheet: which model writes the best chess notes?"), ("tiers", "Cheat Sheet: the three tiers"), ("tournament", "Cheat Sheet: the Cheat Sheet Open")):
        (out / f"{name}.html").write_text(filled.replace("/*PAGE*/", "home" if name == "index" else name).replace("/*TITLE*/", title))
    print(f"{len(models)} models, {len(entries)} sheets, {len(picks)} featured games -> {out}/index.html")


if __name__ == "__main__":
    main(*sys.argv[1:])
