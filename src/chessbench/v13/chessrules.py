"""Shared adjudication for games and imagined lines."""

import chess


def outcome(board):
    result = board.outcome(claim_draw=False)
    if result is not None: return result
    # Do not terminate a winning position merely because SOME alternative next
    # move could claim a draw. Only actual repetitions/elapsed halfmoves count.
    if board.is_repetition(3):
        return chess.Outcome(chess.Termination.THREEFOLD_REPETITION, None)
    if board.is_fifty_moves():
        return chess.Outcome(chess.Termination.FIFTY_MOVES, None)
    return None
