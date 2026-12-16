"""Two Minutes - reference bot for the effort budget, compiled from
constitution.json by hand the way the builder agent would compile it.

It exists to show the regime is livable: what a person can actually do at the
board in a classical time control, and how much strength that buys. Read the
constitution first; this file only executes it literally.

Effort per move, priced by chessbench.scoring.effort:
  listing the legal moves        2 x moves      (~80 in a middlegame)
  reading the destination square 1 x moves      (~40)
  testing the shortlist          10 + 6 + 2 each (~72 for four)
  mate, per candidate            8 when refuted (~32 for four)
  stalemate and repetition       8 + 15, on the intended move only
"""

import chess

VALUE = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}

SHORTLIST = 4


def centre_closeness(square: int) -> int:
    """3 minus files from the d/e files, minus ranks from the 4th/5th ranks."""
    file_distance = min(abs(chess.square_file(square) - 3),
                        abs(chess.square_file(square) - 4))
    rank_distance = min(abs(chess.square_rank(square) - 3),
                        abs(chess.square_rank(square) - 4))
    return 3 - file_distance - rank_distance


def move_code(move: chess.Move) -> tuple:
    return (move.from_square, move.to_square, move.promotion or 0)


def gain(board: chess.Board, move: chess.Move) -> int:
    """One look at the destination square, then arithmetic. No move is played."""
    captured = board.piece_at(move.to_square)
    total = VALUE[captured.piece_type] if captured else 0
    if captured is None and board.is_en_passant(move):
        total += VALUE[chess.PAWN]
    if move.promotion == chess.QUEEN:
        total += 800
    return total + centre_closeness(move.to_square)


def spoiled(board: chess.Board, move: chess.Move) -> bool:
    """Check the move you actually intend to play, not every candidate."""
    board.push(move)
    bad = (board.is_stalemate() or board.is_repetition(2))
    board.pop()
    return bad


def choose_move(fen: str):
    try:
        board = chess.Board(fen)
        moves = list(board.legal_moves)
        if not moves:
            return None

        scored = sorted(moves, key=lambda m: (-gain(board, m), move_code(m)))
        shortlist = scored[:SHORTLIST]

        ranked = []
        for move in shortlist:
            merit = gain(board, move)
            piece = board.piece_at(move.from_square)
            board.push(move)
            # Mate ends it. Cheap to ask: refuting only costs finding the
            # opponent one legal reply.
            if board.is_checkmate():
                board.pop()
                return move.uci()
            if board.is_attacked_by(not piece.color, move.to_square):
                merit -= VALUE[piece.piece_type]
            board.pop()
            ranked.append((-merit, move_code(move), move))

        ranked.sort()
        best = ranked[0][2]
        if len(ranked) > 1 and spoiled(board, best):
            best = ranked[1][2]
        return best.uci()
    except Exception:
        return None
