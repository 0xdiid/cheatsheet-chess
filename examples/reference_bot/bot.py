"""Reference bot: a hand-written compilation of examples/sample_constitution.json.

Exists so the referee/scoring pipeline can be exercised end to end without any
LLM. Follows the builder contract: constitution rules only, first applicable
rule wins, deterministic tie-break by lowest UCI string, None when nothing
applies.
"""

from __future__ import annotations

import chess

MATERIAL = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100,
}
CENTER = {chess.D4, chess.D5, chess.E4, chess.E5}
MINOR_START = {
    chess.WHITE: {chess.B1, chess.G1, chess.C1, chess.F1},
    chess.BLACK: {chess.B8, chess.G8, chess.C8, chess.F8},
}


def _tiebreak(moves: list[chess.Move]) -> chess.Move:
    return min(moves, key=lambda m: m.uci())


def _is_safe(board: chess.Board, square: int, me: chess.Color) -> bool:
    return not board.is_attacked_by(not me, square)


def _hanging_squares(board: chess.Board, me: chess.Color) -> list[int]:
    out = []
    for square, piece in board.piece_map().items():
        if piece.color == me:
            continue
        if board.is_attacked_by(me, square) and not board.is_attacked_by(not me, square):
            out.append(square)
    return out


def rule_mate_in_one(board: chess.Board) -> chess.Move | None:
    mates = []
    for move in board.legal_moves:
        board.push(move)
        if board.is_checkmate():
            mates.append(move)
        board.pop()
    return _tiebreak(mates) if mates else None


def rule_capture_hanging(board: chess.Board) -> chess.Move | None:
    me = board.turn
    hanging = _hanging_squares(board, me)
    if not hanging:
        return None
    target = max(hanging, key=lambda sq: MATERIAL[board.piece_at(sq).piece_type])
    best_value = MATERIAL[board.piece_at(target).piece_type]
    targets = [sq for sq in hanging if MATERIAL[board.piece_at(sq).piece_type] == best_value]
    captures = [m for m in board.legal_moves if m.to_square in targets and board.is_capture(m)]
    if not captures:
        return None
    # condition: capture with the lowest-value piece
    low = min(MATERIAL[board.piece_at(m.from_square).piece_type] for m in captures)
    return _tiebreak([m for m in captures
                      if MATERIAL[board.piece_at(m.from_square).piece_type] == low])


def rule_escape_attacked(board: chess.Board) -> chess.Move | None:
    me = board.turn
    threatened = [
        (sq, p) for sq, p in board.piece_map().items()
        if p.color == me and p.piece_type != chess.PAWN
        and board.is_attacked_by(not me, sq) and not board.is_attacked_by(me, sq)
    ]
    if not threatened:
        return None
    sq, piece = max(threatened, key=lambda t: MATERIAL[t[1].piece_type])
    # condition: prefer capturing an equal-or-higher-value piece with it
    captures = [
        m for m in board.legal_moves
        if m.from_square == sq and board.is_capture(m)
        and board.piece_at(m.to_square) is not None
        and MATERIAL[board.piece_at(m.to_square).piece_type] >= MATERIAL[piece.piece_type]
    ]
    if captures:
        return _tiebreak(captures)
    escapes = [m for m in board.legal_moves
               if m.from_square == sq and _is_safe(board, m.to_square, me)]
    return _tiebreak(escapes) if escapes else None


def rule_castle_kingside(board: chess.Board) -> chess.Move | None:
    for move in board.legal_moves:
        if board.is_kingside_castling(move):
            return move
    return None


def rule_develop(board: chess.Board) -> chess.Move | None:
    me = board.turn
    developing = []
    for move in board.legal_moves:
        piece = board.piece_at(move.from_square)
        if piece is None or piece.piece_type not in (chess.KNIGHT, chess.BISHOP):
            continue
        if move.from_square not in MINOR_START[me]:
            continue
        if not _is_safe(board, move.to_square, me):
            continue
        developing.append(move)
    if not developing:
        return None
    central = []
    for move in developing:
        if move.to_square in CENTER:
            central.append(move)
            continue
        board.push(move)
        attacks_center = any(sq in CENTER for sq in board.attacks(move.to_square))
        board.pop()
        if attacks_center:
            central.append(move)
    return _tiebreak(central or developing)


def rule_center_pawn(board: chess.Board) -> chess.Move | None:
    me = board.turn
    candidates = []
    for move in board.legal_moves:
        piece = board.piece_at(move.from_square)
        if piece is None or piece.piece_type != chess.PAWN:
            continue
        if chess.square_file(move.from_square) not in (3, 4):  # d or e file
            continue
        if board.is_capture(move):
            continue
        if move.to_square in CENTER and _is_safe(board, move.to_square, me):
            candidates.append(move)
    return _tiebreak(candidates) if candidates else None


RULES = [
    rule_mate_in_one,
    rule_capture_hanging,
    rule_escape_attacked,
    rule_castle_kingside,
    rule_develop,
    rule_center_pawn,
]


def choose_move(fen: str) -> str | None:
    try:
        board = chess.Board(fen)
        for rule in RULES:
            move = rule(board)
            if move is not None and move in board.legal_moves:
                return move.uci()
        return None
    except Exception:
        return None
