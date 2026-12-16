"""Shared chess concepts with explicit recognition steps, never an engine oracle."""

from __future__ import annotations

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def entry(context, typ, title, procedure, caution=""):
    return {"context": context, "type": typ, "title": title, "procedure": procedure, "caution": caution}


CATALOG = {
    "capture": entry("move", "bool", "Capture", "The move removes an enemy piece, including en passant."),
    "capture_value": entry("move", "number", "Captured material", "Read the captured piece's value: pawn 1, knight/bishop 3, rook 5, queen 9; otherwise 0."),
    "moving_value": entry("move", "number", "Moving piece value", "Read the moving piece's material value; king 0 is a counting convention, never permission to lose it."),
    "promotion": entry("move", "bool", "Promotion", "The pawn becomes another piece on its final rank."),
    "promotion_value": entry("move", "number", "Promotion value", "Read the promoted piece's value, or 0 if this is not a promotion."),
    "castle": entry("move", "bool", "Castling", "The legal move castles the king and rook."),
    "gives_check": entry("move", "bool", "Gives check", "Imagine the move; determine whether the opponent's king is attacked."),
    "gives_mate": entry("move", "bool", "Gives checkmate", "Imagine the move. The opponent must be in check and have no legal reply.", "Checking moves must be found across the whole board; a prefix is not a complete mate check."),
    "gives_stalemate": entry("move", "bool", "Gives stalemate", "Imagine the move. The opponent has no legal reply and is not in check."),
    "allows_capture": entry("move", "bool", "Moved piece can be captured", "Imagine the move. Look for a legal opponent capture of the moved piece, including en passant.", "Checks legality, including pins. Does not test what happens after a recapture."),
    "safe": entry("move", "bool", "Immediate safety", "Imagine the move; no legal opponent reply captures the moved piece.", "This does not prove that the move avoids mate or preserves the other pieces."),
    "attacked": entry("move", "bool", "Moved piece is attacked", "Imagine the move; determine whether an enemy piece geometrically attacks its square.", "Includes attacks by pinned pieces; use immediate safety to check legal captures."),
    "defended": entry("move", "bool", "Moved piece is defended", "Imagine the move; determine whether another friendly piece geometrically attacks its square.", "A defender can be pinned or overloaded. Defence is not a guarantee of safety."),
    "hanging": entry("move", "bool", "Moved piece is hanging", "Imagine the move; its square is attacked by an enemy piece and has no friendly geometric defender.", "Verify important exchanges; geometric attacks include pinned pieces."),
    "fork": entry("move", "bool", "Fork pattern", "Imagine the move. The moved piece geometrically attacks at least two enemy pieces, counting the king.", "A pattern, not a promised material gain. Pinned attackers and defended targets can make a fork ineffective."),
    "fork_targets": entry("move", "number", "Fork targets", "Imagine the move and count enemy pieces attacked by the moved piece."),
    "fork_value": entry("move", "number", "Lesser fork target", "For a fork, compare the two most valuable attacked enemy pieces and use the lesser value; treat a king target as above a queen. Otherwise 0.", "The opponent may escape both threats. Verify important forks with a calculation."),
    "pin": entry("move", "bool", "Absolute pin created", "Imagine the move. The moved sliding piece attacks an enemy piece that cannot leave its line without exposing its king.", "A pinned piece may still move along the pin line or capture the pinning piece."),
    "hanging_targets": entry("move", "number", "Undefended targets", "Imagine the move. Count attacked enemy non-king pieces with no geometric defender.", "Geometric defenders include pinned pieces; this is a recognition cue, not an exchange calculation."),
    "recapture": entry("move", "bool", "Recapture", "The preceding move was a capture, and this move captures the piece that made it."),
    "development": entry("move", "bool", "Develop a minor piece", "Move your knight or bishop from its original starting square to a square off the back rank.", "A returned or replacement piece can satisfy this geometric definition; it is not a history of development."),
    "centralization": entry("move", "number", "Move toward the centre", "Compare doubled Manhattan distance to the board centre before and after the move; positive means closer."),
    "advance": entry("move", "number", "Forward progress", "Subtract the source rank from the destination rank, measured from the mover's side.", "Advancing is not automatically good, particularly for the king or a hanging piece."),
    "outpost": entry("move", "bool", "Pawn-supported outpost square", "The destination is on the fourth rank or beyond from your side, defended by your pawn, and no enemy pawn on either adjacent file lies ahead of it.", "This only excludes a pawn challenge by straight advance; captures can change the pawn structure."),
    "repeats": entry("move", "bool", "Repeats a position", "Imagine the move; the resulting position has already occurred in the game."),
    "in_check": entry("position", "bool", "Side to move is in check", "Determine whether the king of the side whose turn it is is attacked."),
    "endgame": entry("position", "bool", "Sparse ending", "There are at most six pieces other than pawns and kings across both sides.", "A fixed phase convention, not a claim that every such position is simple."),
    "ahead": entry("position", "bool", "Material advantage", "Your material balance is greater than zero, using 1/3/3/5/9 values."),
    "material": entry("position", "number", "Material balance", "Count once: your piece values minus the opponent's, using 1/3/3/5/9 and kings 0. Along an imagined line, update only for captures and promotions; quiet moves preserve the balance."),
    "development_balance": entry("position", "number", "Development balance", "Count opposing knights/bishops still on original squares, then subtract your count."),
    "centre": entry("position", "number", "Central control balance", "For d4, e4, d5, e5, count squares attacked by you minus squares attacked by the opponent."),
    "king_safety": entry("position", "number", "King shelter balance", "For each king, count adjacent friendly pawns and subtract adjacent squares attacked by the enemy; compare your result with the opponent's."),
    "king_confinement": entry("position", "number", "Opposing king near the edge", "Take 7 minus the opponent king's distance to its nearest board edge.", "Use while converting an advantage; it does not by itself avoid stalemate."),
    "king_proximity": entry("position", "number", "King support", "Take 7 minus the Chebyshev distance between the kings, so larger means closer.", "Use in suitable endings, not as a general opening preference."),
    "king_mobility": entry("position", "number", "Opposing king's legal destinations", "Give the opponent the turn on the imagined board and count legal moves by their king.", "A recognition cue for confinement; always check stalemate separately."),
}


def captured_square(board, move):
    if board.is_en_passant(move):
        return move.to_square + (-8 if board.turn == chess.WHITE else 8)
    return move.to_square


class Facts:
    """Per-position observations are retained within a decision and charged once.

    Every concept lookup is charged; its recognition procedure is charged on
    first use in that position. Child boards retain the actual move history.
    """

    def __init__(self, board, me, meter, *, parent=None, incoming=None, depth=0):
        self.board, self.me, self.meter = board, me, meter
        self.parent, self.incoming, self.depth = parent, incoming, depth
        self.cache, self.children = {}, {}

    def view(self, me):
        if me == self.me: return self
        other = Facts(self.board, me, self.meter, parent=self.parent, incoming=self.incoming, depth=self.depth)
        other.cache, other.children = self.cache, self.children
        return other

    def read(self, n=1):
        self.meter.charge("inspection", n)

    def attack(self, color, square):
        self.meter.charge("attack")
        return self.board.is_attacked_by(color, square)

    def legal(self):
        if "legal" not in self.cache:
            self.read(64)
            moves = sorted(self.board.legal_moves, key=lambda m: m.uci())
            self.meter.charge("legal_move", len(moves))
            self.meter.charge("memory", len(moves))
            self.cache["legal"] = moves
        return self.cache["legal"]

    def child(self, move):
        key = move.uci()
        if key not in self.children:
            self.meter.imagine(self.depth + 1)
            board = self.board.copy(stack=True)
            board.push(move)
            self.children[key] = Facts(board, self.me, self.meter, parent=self, incoming=move, depth=self.depth + 1)
        return self.children[key].view(self.me)

    def feature(self, name, move=None):
        self.meter.charge("lookup")
        key = (name, move.uci() if move else None, self.me if CATALOG[name]["context"] == "position" else None)
        if key not in self.cache:
            if CATALOG[name]["context"] == "move":
                if move is None:
                    raise ValueError(f"{name} requires a move")
                result = self.move_feature(name, move)
            else:
                result = self.position_feature(name)
            self.cache[key] = result
        return self.cache[key]

    def move_feature(self, name, move):
        b = self.board
        self.read()
        mover = b.piece_at(move.from_square)
        if name == "capture": return b.is_capture(move)
        if name == "capture_value":
            victim = b.piece_at(captured_square(b, move))
            return VALUES[victim.piece_type] if victim and victim.color != b.turn else 0
        if name == "moving_value": return VALUES[mover.piece_type]
        if name == "promotion": return move.promotion is not None
        if name == "promotion_value": return VALUES.get(move.promotion, 0)
        if name == "castle": return b.is_castling(move)
        if name == "recapture":
            if not b.move_stack or not b.is_capture(move): return False
            previous = b.copy(stack=True)
            last = previous.pop()
            self.meter.charge("history")
            return previous.is_capture(last) and captured_square(b, move) == last.to_square
        if name == "development":
            starts = (chess.B1, chess.G1) if mover.piece_type == chess.KNIGHT else (chess.C1, chess.F1) if mover.piece_type == chess.BISHOP else ()
            if not b.turn: starts = tuple(s + 56 for s in starts)
            return move.from_square in starts and chess.square_rank(move.to_square) != (0 if b.turn else 7)
        if name == "centralization":
            self.meter.charge("arithmetic", 5)
            distance = lambda s: abs(2 * chess.square_file(s) - 7) + abs(2 * chess.square_rank(s) - 7)
            return distance(move.from_square) - distance(move.to_square)
        if name == "advance":
            self.meter.charge("arithmetic")
            return (chess.square_rank(move.to_square) - chess.square_rank(move.from_square)) * (1 if b.turn else -1)
        if name == "outpost":
            child = self.child(move)
            square = move.to_square
            rank = chess.square_rank(square) if b.turn else 7 - chess.square_rank(square)
            self.meter.charge("attack")
            defended = child.board.attackers(b.turn, square) & child.board.pieces(chess.PAWN, b.turn)
            pawns = list(child.board.pieces(chess.PAWN, not b.turn)); self.read(len(pawns))
            return rank >= 3 and bool(defended) and not any(abs(chess.square_file(p) - chess.square_file(square)) == 1 and
                (chess.square_rank(p) if b.turn else 7 - chess.square_rank(p)) > rank for p in pawns)
        child = self.child(move)
        if name == "gives_check": return child.feature("in_check")
        if name == "gives_mate": return child.feature("in_check") and not child.legal()
        if name == "gives_stalemate": return not child.feature("in_check") and not child.legal()
        if name == "attacked": return child.attack(not b.turn, move.to_square)
        if name == "defended": return child.attack(b.turn, move.to_square)
        if name == "hanging": return child.attack(not b.turn, move.to_square) and not child.attack(b.turn, move.to_square)
        if name in ("safe", "allows_capture"):
            child.read(len(child.legal()))
            result = any(child.board.is_capture(reply) and captured_square(child.board, reply) == move.to_square for reply in child.legal())
            return not result if name == "safe" else result
        if name == "repeats":
            self.meter.charge("history", max(1, len(child.board.move_stack)))
            return child.board.is_repetition(2)
        child.meter.charge("attack")
        targets = list(child.board.attacks(move.to_square) & child.board.occupied_co[not b.turn])
        child.read(len(targets))
        if name == "fork": return len(targets) >= 2
        if name == "fork_targets": return len(targets)
        if name == "fork_value":
            self.meter.charge("comparison", max(1, len(targets) ** 2))
            values = sorted((100 if child.board.piece_type_at(s) == chess.KING else VALUES[child.board.piece_type_at(s)] for s in targets), reverse=True)
            return values[1] if len(values) > 1 else 0
        if name == "pin":
            if mover.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN) and move.promotion not in (chess.BISHOP, chess.ROOK, chess.QUEEN): return False
            for s in targets:
                child.meter.charge("attack")
                if child.board.is_pinned(not b.turn, s) and move.to_square in child.board.pin(not b.turn, s): return True
            return False
        if name == "hanging_targets":
            return sum(child.board.piece_type_at(s) != chess.KING and not child.attack(not b.turn, s) for s in targets)
        raise ValueError(f"unimplemented move concept: {name}")

    def position_feature(self, name):
        b, me = self.board, self.me
        if name == "in_check":
            self.meter.charge("attack")
            return b.is_check()
        if name in ("material", "endgame"):
            if name == "material" and self.parent is not None:
                previous = self.parent.view(me)
                total = previous.feature("material")
                move = self.incoming
                previous.read(2)
                if previous.board.is_capture(move):
                    victim = previous.board.piece_at(captured_square(previous.board, move))
                    self.meter.charge("arithmetic")
                    total += VALUES[victim.piece_type] * (1 if previous.board.turn == me else -1)
                if move.promotion:
                    self.meter.charge("arithmetic", 2)
                    total += (VALUES[move.promotion] - 1) * (1 if previous.board.turn == me else -1)
                return total
            self.read(64)
            pieces = b.piece_map()
            if name == "endgame": return sum(p.piece_type not in (chess.PAWN, chess.KING) for p in pieces.values()) <= 6
            self.meter.charge("arithmetic", len(pieces))
            return sum(VALUES[p.piece_type] * (1 if p.color == me else -1) for p in pieces.values())
        if name == "ahead": return self.feature("material") > 0
        if name == "development_balance":
            self.read(8)
            def undeveloped(color):
                base = 0 if color else 56
                return sum(b.piece_at(s + base) == chess.Piece(p, color) for s, p in ((1, chess.KNIGHT), (2, chess.BISHOP), (5, chess.BISHOP), (6, chess.KNIGHT)))
            self.meter.charge("arithmetic")
            return undeveloped(not me) - undeveloped(me)
        if name == "centre":
            self.meter.charge("arithmetic", 8)
            return sum(int(self.attack(me, s)) - int(self.attack(not me, s)) for s in (chess.D4, chess.E4, chess.D5, chess.E5))
        self.read(2)
        mine, enemy = b.king(me), b.king(not me)
        if name == "king_mobility":
            other = b.copy(stack=False); other.turn = not me
            self.read(8); self.meter.charge("attack", 8)
            return len(list(other.generate_legal_moves(from_mask=chess.BB_SQUARES[enemy])))
        if name == "king_confinement":
            f, r = chess.square_file(enemy), chess.square_rank(enemy)
            self.meter.charge("arithmetic", 4)
            return 7 - min(f, r, 7 - f, 7 - r)
        if name == "king_proximity":
            self.meter.charge("arithmetic", 3)
            return 7 - chess.square_distance(mine, enemy)
        if name == "king_safety":
            def shelter(color, king):
                squares = list(chess.SquareSet(chess.BB_KING_ATTACKS[king]))
                self.read(len(squares)); self.meter.charge("arithmetic", len(squares) * 2)
                return sum(int(b.piece_at(s) == chess.Piece(chess.PAWN, color)) - int(self.attack(not color, s)) for s in squares)
            return shelter(me, mine) - shelter(not me, enemy)
        raise ValueError(f"unimplemented position concept: {name}")
