"""Deterministic interpretation with reservations before every semantic action."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field

import chess

from .policy import Expr, Policy

DEFAULT_COSTS = {
    "logic": 1, "arithmetic": 1, "comparison": 1, "lookup": 2,
    "inspection": 1, "legal_move": 2, "attack": 6, "terminal": 8,
    "history": 15, "imagine": 10, "restore": 2, "memory": 1,
}


class BudgetStop(Exception):
    pass


class ProcedureError(ValueError):
    pass


@dataclass
class Meter:
    limit: int
    costs: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_COSTS))
    max_memory: int = 256
    deadline: float | None = None
    spent: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    memory: int = 0
    peak_memory: int = 0
    max_imagined_depth: int = 0
    stop_reason: str | None = None

    def __post_init__(self):
        if self.limit < 1 or set(self.costs) != set(DEFAULT_COSTS) or any(type(v) is not int or v < 1 for v in self.costs.values()):
            raise ValueError("budget and every declared operation cost must be positive integers")

    def reserve(self, **actions: int):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            self.stop_reason = "wall_timeout"
            raise BudgetStop
        cost = sum(self.costs[k] * n for k, n in actions.items())
        if self.spent + cost > self.limit:
            self.stop_reason = "effort"
            raise BudgetStop
        self.spent += cost
        for k, n in actions.items():
            self.counts[k] = self.counts.get(k, 0) + n

    def remember(self, n=1):
        if self.memory + n > self.max_memory:
            self.stop_reason = "memory"
            raise BudgetStop
        self.reserve(memory=n)
        self.memory += n
        self.peak_memory = max(self.memory, self.peak_memory)

    def report(self):
        return {"limit": self.limit, "spent": self.spent, "operations": self.counts,
                "peak_memory": self.peak_memory, "max_imagined_depth": self.max_imagined_depth,
                "stop_reason": self.stop_reason, "calibration": "provisional; no human time claim"}


@dataclass
class Decision:
    move: str | None
    permitted_moves: list[str]
    rule: str | None
    status: str
    effort: dict
    trace: list[dict]
    error: str | None = None

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class MoveValue:
    """A move's mechanics belong to the position where it was discovered.

    Keep a private origin board rather than consulting an imagined successor.
    Metadata inspection is charged when requested, not eagerly for every move.
    Equality remains coordinate equality, as for historical move occurrences.
    """

    move: chess.Move
    origin: chess.Board = field(compare=False, repr=False)

    def uci(self):
        return self.move.uci()

    @property
    def from_square(self):
        return self.move.from_square

    @property
    def to_square(self):
        return self.move.to_square

    @property
    def promotion(self):
        return self.move.promotion


def move_key(move: chess.Move):
    return chess.square_name(move.from_square), chess.square_name(move.to_square), chess.piece_symbol(move.promotion) if move.promotion else ""


def piece_name(piece: chess.Piece | None):
    return chess.piece_name(piece.piece_type) if piece else "none"


class Interpreter:
    def __init__(self, policy: Policy, budget=1500, *, costs=None, max_memory=256, wall_seconds=5.0):
        self.policy = policy
        self.budget = budget
        self.costs = dict(DEFAULT_COSTS if costs is None else costs)
        self.max_memory = max_memory
        self.wall_seconds = wall_seconds

    def decide(self, board: chess.Board, *, remaining_game_effort: int | None = None) -> Decision:
        # No mutable state survives between decisions or games. Board copies
        # preserve the complete move stack, including hypothetical continuations.
        if not board.is_valid():
            raise ProcedureError("invalid input chess position")
        self.board = board.copy(stack=True)
        self.me = board.turn
        self.definitions = {d.id: d for d in self.policy.definitions}
        self.trace = []
        self.active_rule = None
        limit = min(self.budget, remaining_game_effort) if remaining_game_effort is not None else self.budget
        if limit <= 0:
            return Decision(None, [], None, "game_budget", {"spent": 0, "limit": 0}, [])
        self.meter = Meter(limit, dict(self.costs), self.max_memory,
                           time.monotonic() + self.wall_seconds)
        fallback = None
        best: list[chess.Move] = []
        status, error = "no_rule", None
        rule_id = None
        try:
            self.meter.reserve(terminal=1)
            if self.board.is_game_over():
                status = "terminal"
            else:
                if self.policy.fallback == "first_legal":
                    fallback = self.moves(limit=1)[0]
                base_memory = self.meter.memory
                for rule in self.policy.rules:
                    self.active_rule = rule.id
                    self.trace.append({"event": "rule_start", "rule": rule.id})
                    self.meter.memory = base_memory
                    best = []
                    eligible = self.eval(rule.when, {})
                    self.trace.append({"event": "guard", "rule": rule.id, "result": eligible})
                    if not eligible:
                        continue
                    candidates = []
                    for move in self.moves(rule.source, rule.scan_limit):
                        if self.eval(rule.where, {"move": move}):
                            self.meter.remember()
                            if rule.select == "first":
                                best = [move]
                                break
                            candidates.append(move)
                        else:
                            self.trace.append({"event": "rejected", "rule": rule.id, "move": move.uci()})
                    if best:
                        status, rule_id = "selected", rule.id
                        break
                    if rule.shortlist:
                        ranked = []
                        for move in candidates:
                            value = self.eval(rule.shortlist.by, {"move": move})
                            self.insert(ranked, (value, move))
                        candidates = [m for _, m in ranked[:rule.shortlist.size]]
                        self.trace.append({"event": "shortlist", "rule": rule.id, "moves": [m.uci() for m in candidates]})
                    score = None
                    for move in candidates:
                        value = self.eval(rule.prefer, {"move": move})
                        self.meter.reserve(comparison=1)
                        if score is None or value > score:
                            score, best = value, [move]
                        elif value == score:
                            best.append(move)
                        self.trace.append({"event": "candidate", "rule": rule.id, "move": move.uci(), "score": value})
                    if best:
                        status, rule_id = "selected", rule.id
                        break
        except BudgetStop:
            status = "wall_timeout" if self.meter.stop_reason == "wall_timeout" else "budget_stop"
            if self.policy.on_budget == "fallback":
                best = []
            elif best:
                rule_id = self.active_rule
        except (ProcedureError, OverflowError) as exc:
            status, error, best, fallback = "invalid_procedure", str(exc), [], None
        # Equal preferences preserve the deterministic candidate order. This
        # machine tie-break adds no strategic criterion. Humans may choose any
        # equally preferred completed candidate, including on an early stop.
        if not best and fallback is not None:
            best = [fallback]
        permitted = [m.uci() for m in sorted(best, key=move_key)]
        chosen = permitted[0] if permitted else None
        self.trace.append({"event": "decision", "rule": rule_id, "move": chosen,
                           "permitted_moves": permitted, "status": status,
                           "interrupted_rule": self.active_rule if status in ("budget_stop", "wall_timeout", "invalid_procedure") else None})
        return Decision(chosen, permitted, rule_id, status, self.meter.report(), self.trace, error)

    def moves(self, source="legal", limit=218):
        """Canonical piece-by-piece discovery; stop after the declared prefix.

        Complete and order the moves of each inspected piece. These discoveries
        are billed even if only part of that piece's move list fits the prefix.
        Captures and piece types are chess mechanics, selected by the author.
        """
        ordered = []
        origin = self.board.copy(stack=False)
        for square in sorted(chess.SQUARES, key=chess.square_name):
            self.meter.reserve(inspection=1)
            piece = self.board.piece_at(square)
            if piece is None or piece.color != self.board.turn or (source not in ("legal", "captures") and chess.piece_name(piece.piece_type) != source):
                continue
            found = []
            generator = self.board.generate_legal_captures if source == "captures" else self.board.generate_legal_moves
            # The iterator order is normalized before insertion comparison
            # charging, so library generator ordering cannot change the tariff.
            generated = []
            for move in generator(from_mask=chess.BB_SQUARES[square]):
                self.meter.reserve(legal_move=1)
                self.meter.remember()
                generated.append(MoveValue(move, origin))
            for move in sorted(generated, key=move_key, reverse=True):
                pos = len(found)
                while pos:
                    self.meter.reserve(comparison=1)
                    if move_key(found[pos - 1]) <= move_key(move):
                        break
                    pos -= 1
                found.insert(pos, move)
            ordered.extend(found[:limit - len(ordered)])
            if len(ordered) >= limit:
                break
        self.trace.append({"event": "discover", "source": source, "limit": limit, "moves": [m.uci() for m in ordered]})
        return ordered

    def insert(self, ranked, entry):
        pos = len(ranked)
        while pos:
            self.meter.reserve(comparison=1)
            if ranked[pos - 1][0] >= entry[0]:
                break
            pos -= 1
        ranked.insert(pos, entry)

    def eval(self, e: Expr, env: dict, depth=0):
        try:
            return self._eval(e, env, depth)
        except (ProcedureError, OverflowError) as exc:
            if not any(t["event"] == "error" for t in self.trace):
                self.trace.append({"event": "error", "rule": self.active_rule,
                                   "expression": e.model_dump(exclude_none=True),
                                   "bindings": self.display(env), "fen": self.board.fen(),
                                   "depth": depth, "error": str(exc)})
            raise

    def _eval(self, e: Expr, env: dict, depth=0):
        self.meter.reserve(logic=1)
        op = e.op
        ev = lambda x: self.eval(x, env, depth)
        if op in ("number", "bool", "piece"):
            return e.value
        if op == "square":
            return chess.parse_square(e.value)
        if op == "color":
            return {"me": self.me, "opponent": not self.me, "white": True, "black": False}[e.value]
        if op == "var":
            return env[e.name]
        if op == "call":
            self.meter.reserve(lookup=1)
            d = self.definitions[e.name]
            params = {p.name: ev(a) for p, a in zip(d.parameters, e.args)}
            memory = self.meter.memory
            self.meter.remember(len(params))
            try:
                result = self.eval(d.body, params, depth)
            finally:
                self.meter.memory = memory
            self.trace.append({"event": "definition", "rule": self.active_rule,
                               "id": d.id, "arguments": self.display(params), "result": self.display(result), "depth": depth})
            return result
        if op == "if":
            return ev(e.args[1] if ev(e.args[0]) else e.args[2])
        if op == "and":
            return ev(e.args[0]) and ev(e.args[1])
        if op == "or":
            return ev(e.args[0]) or ev(e.args[1])
        if op in ("any_square", "sum_squares", "any_move"):
            memory = self.meter.memory
            self.meter.remember()
            try:
                items = self.moves(limit=e.limit) if op == "any_move" else range(64)
                total = 0
                for item in items:
                    self.meter.reserve(inspection=1)
                    result = self.eval(e.args[0], {**env, e.name: item}, depth)
                    if op == "sum_squares":
                        self.meter.reserve(arithmetic=1)
                        total += result
                    elif result:
                        self.trace.append({"event": "witness", "rule": self.active_rule, "variable": e.name,
                                           "value": item.uci() if isinstance(item, MoveValue) else chess.square_name(item)})
                        return True
                return total if op == "sum_squares" else False
            finally:
                self.meter.memory = memory
        if op == "after":
            move = ev(e.args[0])
            if move.origin.fen() != self.board.fen() or move.move not in self.board.legal_moves:
                raise ProcedureError(f"after requires the move's discovery position; cannot imagine {move.uci()} in {self.board.fen()}")
            self.meter.reserve(imagine=1, restore=1)
            self.meter.max_imagined_depth = max(self.meter.max_imagined_depth, depth + 1)
            self.trace.append({"event": "imagine", "rule": self.active_rule, "move": move.uci(), "depth": depth + 1})
            self.board.push(move.move)
            try:
                return self.eval(e.args[1], env, depth + 1)
            finally:
                self.board.pop()
                self.trace.append({"event": "restore", "depth": depth})
        args = [ev(a) for a in e.args]
        if op in ("add", "sub", "mul", "min", "max", "abs"):
            self.meter.reserve(arithmetic=1)
            result = {"add": lambda: args[0] + args[1], "sub": lambda: args[0] - args[1],
                      "mul": lambda: args[0] * args[1], "min": lambda: min(args),
                      "max": lambda: max(args), "abs": lambda: abs(args[0])}[op]()
            if abs(result) > 10**12:
                raise ProcedureError("arithmetic magnitude exceeds 10^12")
        elif op in ("eq", "lt", "le", "not"):
            self.meter.reserve(comparison=1)
            result = {"eq": lambda: args[0] == args[1], "lt": lambda: args[0] < args[1],
                      "le": lambda: args[0] <= args[1], "not": lambda: not args[0]}[op]()
        elif op == "lookup":
            self.meter.reserve(lookup=1)
            result = e.values[args[0]]
        elif op in ("from", "to", "promotion"):
            self.meter.reserve(inspection=1)
            move = args[0]
            result = move.from_square if op == "from" else move.to_square if op == "to" else chess.piece_name(move.promotion) if move.promotion else "none"
        elif op in ("piece_at", "ours", "theirs"):
            self.meter.reserve(inspection=1)
            piece = self.board.piece_at(args[0])
            result = piece_name(piece) if op == "piece_at" else bool(piece and piece.color == (self.me if op == "ours" else not self.me))
        elif op in ("rank", "file"):
            self.meter.reserve(arithmetic=1)
            result = chess.square_file(args[0]) + 1 if op == "file" else chess.square_rank(args[0]) + 1 if args[1] else 8 - chess.square_rank(args[0])
        elif op in ("attacked", "attacks"):
            self.meter.reserve(attack=1)
            result = self.board.is_attacked_by(args[1], args[0]) if op == "attacked" else args[1] in self.board.attacks(args[0])
        elif op in ("capture", "captured", "castles"):
            self.meter.reserve(inspection=1, legal_move=1)
            move = args[0]
            origin, raw = move.origin, move.move
            result = (origin.is_capture(raw) if op == "capture" else
                      origin.is_castling(raw) if op == "castles" else
                      "pawn" if origin.is_en_passant(raw) else piece_name(origin.piece_at(raw.to_square)))
        elif op in ("check", "mate", "stalemate"):
            self.meter.reserve(terminal=1)
            result = {"check": self.board.is_check, "mate": self.board.is_checkmate, "stalemate": self.board.is_stalemate}[op]()
        elif op in ("repetitions", "move_occurrences"):
            self.meter.reserve(history=1, inspection=len(self.board.move_stack))
            if op == "move_occurrences":
                if not 1 <= args[1] <= 32:
                    raise ProcedureError("move_occurrences window must be 1..32 own turns")
                # Select root player's actual or imagined turns, not the other side's.
                stack = self.board.move_stack
                own = [m for i, m in enumerate(stack) if (self.board.turn if (len(stack) - i) % 2 == 0 else not self.board.turn) == self.me]
                result = own[-args[1]:].count(args[0].move)
            else:
                copy = self.board.copy(stack=True)
                key, result = copy.epd(), 1
                while copy.move_stack:
                    copy.pop()
                    if copy.epd() == key:
                        result += 1
        else:
            raise ProcedureError(f"unsupported operation {op}")
        self.trace.append({"event": "operation", "rule": self.active_rule, "op": op,
                           "args": self.display(args), "result": self.display(result), "depth": depth})
        return result

    @staticmethod
    def display(value):
        if isinstance(value, (chess.Move, MoveValue)):
            return value.uci()
        if isinstance(value, list):
            return [Interpreter.display(v) for v in value]
        if isinstance(value, dict):
            return {k: Interpreter.display(v) for k, v in value.items()}
        return value
