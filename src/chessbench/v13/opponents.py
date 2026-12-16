"""Portable fixed opponents. No ratings or machine-dependent engine fallback."""

import random

import chess

from .vocabulary import VALUES


def material(board, color):
    return sum(VALUES[p.piece_type] * (1 if p.color == color else -1) for p in board.piece_map().values())


def value(board, color):
    if board.is_checkmate(): return -10000 if board.turn == color else 10000
    if board.is_stalemate() or board.is_insufficient_material(): return 0
    return material(board, color)


class Opponent:
    def __init__(self, name, settings):
        if name not in OPPONENTS:
            raise ValueError(f"unknown opponent {name}")
        self.name, self.settings = name, settings

    def pick(self, board, rng):
        legal = sorted(board.legal_moves, key=lambda m: m.uci())
        if self.name in ("principles", "reference"):
            from .baselines import baseline
            from .runtime import Interpreter
            decision = Interpreter(baseline(self.name), self.settings).decide(board)
            if decision.move is None:
                raise RuntimeError("shared-vocabulary reference opponent failed")
            return chess.Move.from_uci(decision.move)
        me = board.turn
        best, candidates = None, []
        for move in legal:
            board.push(move)
            try:
                if board.is_checkmate(): return move
                score = value(board, me)
                if self.name == "defender" and not board.is_game_over():
                    scores = []
                    for reply in list(board.legal_moves):
                        board.push(reply)
                        try: scores.append(value(board, me))
                        finally: board.pop()
                    score = min(scores) if scores else score
            finally:
                board.pop()
            if best is None or score > best:
                best, candidates = score, [move]
            elif score == best:
                candidates.append(move)
        return rng.choice(candidates)


# Ordered roughly by difficulty. Every rung should leave real submissions
# between 0 and 1; add a deeper searcher when the top rung saturates.
OPPONENTS = ("greedy", "principles", "reference", "defender")
DESCRIPTIONS = {
    "greedy": "Immediate mate, otherwise maximize material after one move; seeded ties.",
    "defender": "Immediate mate, otherwise maximize worst material after every legal reply; seeded ties.",
    "principles": "The published shared-principles constitution: no calculation, same vocabulary and limits as the submission.",
    "reference": "The published Classical reference constitution, with the same vocabulary and limits as the submission.",
}
