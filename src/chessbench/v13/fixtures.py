"""Versioned synthetic skill checks and disjoint public/final starting positions.

These are executable chess tasks, not a sample of human performance. Tactical
answers are derived by exact legal-move enumeration under each stated objective.
"""

from functools import lru_cache

import chess

from .records import digest
from .vocabulary import VALUES, captured_square

OPENINGS = {
    "development": ["e2e4 e7e5 g1f3 b8c6", "d2d4 d7d5 c2c4 e7e6", "e2e4 c7c5 b1c3 b8c6", "d2d4 g8f6 g1f3 e7e6",
                    "c2c4 g8f6 b1c3 e7e6", "e2e4 e7e6 d2d3 d7d5", "g1f3 c7c5 c2c4 g8f6", "d2d4 d7d5 c1f4 g8f6"],
    "test": ["e2e4 c7c5 g1f3 d7d6", "d2d4 g8f6 c2c4 g7g6", "e2e4 e7e6 d2d4 d7d5", "c2c4 e7e5 b1c3 g8f6",
             "e2e4 c7c6 d2d4 d7d5", "d2d4 d7d5 g1f3 g8f6", "e2e4 e7e5 f1c4 g8f6", "g1f3 d7d5 g2g3 g8f6",
             "e2e4 d7d6 d2d4 g8f6", "d2d4 f7f5 g2g3 g8f6", "e2e4 e7e5 b1c3 g8f6", "c2c4 c7c5 g1f3 b8c6",
             "e2e4 g7g6 d2d4 f8g7", "d2d4 e7e6 g1f3 c7c5", "e2e4 d7d5 e4d5 d8d5", "g1f3 g8f6 c2c4 e7e6"],
}

TACTICS = {
    "development": [
        ("mate", "7k/5Q2/6K1/8/8/8/8/8 w - - 0 1"),
        ("mate", "6k1/5ppp/8/8/8/8/6PP/4R1K1 w - - 0 1"),
        ("capture", "4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1"),
        ("capture", "4k3/8/8/8/4r3/8/8/4R1K1 w - - 0 1"),
        ("defence", "6k1/8/8/8/8/8/3r4/3Q2K1 w - - 0 1"),
        ("promotion", "7k/P7/6K1/8/8/8/8/8 w - - 0 1"),
        ("fork", "3k3q/8/7N/8/8/8/8/1K6 w - - 0 1"),
        ("mate_two", "7k/8/5K2/8/8/8/8/Q7 w - - 0 1"),
    ],
    "test": [
        ("mate", "7k/8/5K2/8/8/8/8/6Q1 w - - 0 1"),
        ("mate", "k7/pp6/8/8/8/8/5PP1/6KR w - - 0 1"),
        ("mate", "7k/R5R1/5K2/8/8/8/8/8 w - - 0 1"),
        ("mate", "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"),
        ("capture", "6k1/8/8/5q2/8/4N3/8/6K1 w - - 0 1"),
        ("capture", "6k1/8/8/8/1r6/8/8/1R4K1 w - - 0 1"),
        ("capture", "6k1/8/8/8/4q3/8/2B5/6K1 w - - 0 1"),
        ("defence", "7k/8/8/8/8/8/2r5/2Q4K w - - 0 1"),
        ("defence", "6k1/8/8/8/8/8/5r2/5QK1 w - - 0 1"),
        ("promotion", "6k1/1P6/5K2/8/8/8/8/8 w - - 0 1"),
        ("promotion", "7k/2P5/5K2/8/8/8/8/8 w - - 0 1"),
        ("mate", "6k1/8/5K1Q/8/3N3R/B7/3PPPPP/5BNR w - - 0 1"),
        ("fork", "2k3q1/8/8/5N2/8/8/8/1K6 w - - 0 1"),
        ("fork", "q3k3/8/8/1N6/8/8/8/6K1 w - - 0 1"),
        ("mate_two", "7k/8/5K2/8/8/8/Q7/8 w - - 0 1"),
        ("mate_two", "k7/8/2K5/8/8/8/8/5Q2 w - - 0 1"),
    ],
}

CONVERSIONS = {
    "development": ["7k/8/5K2/8/8/8/8/Q7 w - - 0 1", "7k/8/5K2/8/8/8/8/R7 w - - 0 1",
                    "8/8/8/3k4/8/8/8/Q3K3 w - - 0 1", "8/8/8/4k3/8/8/8/R3K3 w - - 0 1",
                    "4k3/p7/8/8/8/8/P7/R3K3 w - - 0 1", "k7/8/8/8/8/8/5PPP/6K1 w - - 0 1"],
    "test": ["k7/8/2K5/8/8/8/8/7Q w - - 0 1", "7k/8/4K3/8/8/8/8/2R5 w - - 0 1",
             "6k1/8/4K3/8/8/8/PP6/3Q4 w - - 0 1", "k7/8/3K4/8/8/8/5PPP/3R4 w - - 0 1",
             "4k3/8/8/8/8/8/8/3QK3 w - - 0 1", "4k3/8/8/8/8/8/8/4K2R w - - 0 1",
             "4k3/8/8/8/8/8/8/R3K2R w - - 0 1", "4k3/8/8/8/8/8/8/2B1K2R w - - 0 1",
             "4k3/pp6/8/8/8/8/PP6/3QK3 w - - 0 1", "4k3/ppp5/8/8/8/8/PPP5/2KR4 w - - 0 1",
             "4k2r/8/8/8/8/8/8/R2QK3 w - - 0 1", "8/8/8/8/8/k7/5PPP/6K1 w - - 0 1"],
}


def _material(board, color):
    return sum(VALUES[p.piece_type] * (1 if p.color == color else -1) for p in board.piece_map().values())


@lru_cache(maxsize=32768)
def _mate_within(fen, plies, attacker):
    board = chess.Board(fen)
    if board.is_checkmate(): return board.turn != attacker
    if plies == 0 or board.is_game_over(): return False
    moves = list(board.legal_moves)
    results = []
    for move in moves:
        if plies == 1 and board.turn == attacker and not board.gives_check(move): continue
        board.push(move)
        result = _mate_within(board.fen(), plies - 1, attacker)
        board.pop()
        if board.turn == attacker and result: return True
        if board.turn != attacker and not result: return False
        results.append(result)
    return bool(results) and all(results) if board.turn != attacker else False


@lru_cache(maxsize=128)
def answers(kind, fen):
    board = chess.Board(fen)
    if not board.is_valid() or board.is_game_over():
        raise ValueError(f"invalid skill fixture: {kind}: {fen}")
    me = board.turn
    scored = []
    for move in list(board.legal_moves):
        capture = board.is_capture(move)
        victim = board.piece_at(captured_square(board, move)) if capture else None
        board.push(move)
        try:
            mate = board.is_checkmate()
            if kind == "mate": score = int(mate)
            elif kind == "mate_two": score = int(_mate_within(board.fen(), 2, me))
            elif kind == "fork":
                targets = list(board.attacks(move.to_square) & board.occupied_co[not me])
                values = sorted((100 if board.piece_type_at(s) == chess.KING else VALUES[board.piece_type_at(s)] for s in targets), reverse=True)
                safe = not any(board.is_capture(reply) and captured_square(board, reply) == move.to_square for reply in board.legal_moves)
                score = 100 if mate else values[1] if safe and len(values) >= 2 else 0
            elif kind == "promotion":
                score = 100 if mate else VALUES.get(move.promotion, 0) if not board.is_stalemate() else -1
            elif kind == "capture":
                safe = not any(board.is_capture(reply) and captured_square(board, reply) == move.to_square for reply in board.legal_moves)
                score = 100 if mate else VALUES[victim.piece_type] if capture and safe else 0
            else:
                replies = []
                for reply in list(board.legal_moves):
                    board.push(reply)
                    try: replies.append(-100 if board.is_checkmate() else _material(board, me))
                    finally: board.pop()
                score = 100 if mate else min(replies, default=_material(board, me))
            scored.append((score, move.uci()))
        finally:
            board.pop()
    best = max(s for s, _ in scored)
    if kind in ("mate", "mate_two", "fork", "capture", "promotion") and best <= 0:
        raise ValueError(f"fixture has no solution: {kind}: {fen}")
    if len({s for s, _ in scored}) == 1:
        raise ValueError(f"fixture does not distinguish choices: {kind}: {fen}")
    return tuple(sorted(m for s, m in scored if s == best))


def tasks(split):
    result = []
    for i, (kind, fen) in enumerate(TACTICS[split]):
        for color in ("white", "black"):
            board = chess.Board(fen)
            if color == "black": board = board.mirror()
            result.append({"id": f"{split}-{kind}-{i}-{color}", "cluster": f"{split}-{kind}-{i}", "kind": kind,
                           "fen": board.fen(), "acceptable": list(answers(kind, board.fen()))})
    return result


def conversions(split):
    result = []
    for i, fen in enumerate(CONVERSIONS[split]):
        for color in ("white", "black"):
            board = chess.Board(fen)
            if color == "black": board = board.mirror()
            if not board.is_valid(): raise ValueError(f"invalid conversion: {fen}")
            result.append({"id": f"{split}-convert-{i}-{color}", "cluster": f"{split}-convert-{i}",
                           "fen": board.fen(), "color": color})
    return result


def protocol(split):
    data = {"version": "classical-tasks-1.6", "source_kind": "constructed", "split": split,
            "openings": OPENINGS[split], "tasks": tasks(split), "conversions": conversions(split),
            "task_objectives": {"mate": "Play mate in one; all legal moves checked.",
                "mate_two": "Force checkmate within three plies against EVERY legal defence; exact exhaustive verification.",
                "fork": "Prefer immediate mate, otherwise the immediately safe fork with the highest lesser target value; a pattern exercise, not a promise of material gain.",
                "capture": "Maximize immediately captured value among captures whose mover cannot legally be taken next move.",
                "defence": "Maximize worst material after every legal opponent reply; mate takes precedence.",
                "promotion": "Prefer immediate mate, otherwise the most valuable non-stalemating promotion."},
            "limitations": "Constructed skill checks and fixed opponents; no human Elo or human-benefit inference. Colour mirrors share a cluster."}
    return {**data, "sha256": digest(data)}


def validate_splits():
    sets = []
    for split in ("development", "test"):
        p = protocol(split)
        boards = {chess.Board(t["fen"]).epd() for t in p["tasks"] + p["conversions"]}
        for text in p["openings"]:
            b = chess.Board()
            for uci in text.split(): b.push_uci(uci)
            if not b.is_valid(): raise ValueError("invalid opening")
            boards.add(b.epd())
        sets.append(boards)
    if sets[0] & sets[1]: raise ValueError("public and final fixtures overlap")
