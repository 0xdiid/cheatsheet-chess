"""Auditable recognition, ordered choices, and selective adversarial calculation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import time

import chess

from .config import DEFAULTS
from .chessrules import outcome
from .vocabulary import Facts, CATALOG

COSTS = {"inspection": 1, "legal_move": 2, "memory": 1, "lookup": 1,
         "comparison": 1, "arithmetic": 1, "attack": 4, "history": 1, "imagine": 8, "restore": 2}


class Stop(Exception):
    pass


class CalculationStop(Exception):
    pass


@dataclass
class Meter:
    limit: int
    max_positions: int
    deadline: float | None = None
    spent: int = 0
    operations: dict = field(default_factory=dict)
    positions: int = 0
    depth: int = 0
    stop_reason: str | None = None

    def charge(self, action, n=1):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            self.stop_reason = "wall_timeout"
            raise Stop
        if self.spent + COSTS[action] * n > self.limit:
            self.stop_reason = "work"
            raise Stop
        self.spent += COSTS[action] * n
        self.operations[action] = self.operations.get(action, 0) + n

    def imagine(self, depth):
        if self.positions >= self.max_positions:
            self.stop_reason = "imagined_positions"
            raise Stop
        # Reserve both actions before changing the board.
        if self.spent + COSTS["imagine"] + COSTS["restore"] > self.limit:
            self.stop_reason = "work"
            raise Stop
        self.charge("imagine"); self.charge("restore")
        self.positions += 1
        self.depth = max(self.depth, depth)

    def report(self):
        return {"spent": self.spent, "limit": self.limit, "operations": self.operations,
                "imagined_positions": self.positions, "max_imagined_depth": self.depth,
                "stop_reason": self.stop_reason, "calibration": "provisional; not human seconds"}


@dataclass
class Decision:
    move: str | None
    rule: str | None
    status: str
    permitted_moves: list[str]
    effort: dict
    trace: list[dict]
    calculation: dict | None = None
    error: str | None = None

    def to_dict(self):
        return asdict(self)


class Interpreter:
    def __init__(self, constitution, settings=DEFAULTS):
        self.policy, self.settings = constitution, settings
        self.definitions = {d.id: d.condition for d in constitution.definitions}
        self.calculations = {c.id: c for c in constitution.calculations}

    def concept(self, name, facts, move=None):
        if name in self.definitions:
            facts.meter.charge("lookup")
            return self.condition(self.definitions[name], facts, move)
        if move is not None and CATALOG[name]["context"] == "position":
            return facts.child(move).feature(name)
        return facts.feature(name, move)

    def condition(self, condition, facts, move=None):
        if condition is None: return True
        facts.meter.charge("comparison")
        if condition.all:
            return all(self.condition(c, facts, move) for c in condition.all)
        if condition.any:
            return any(self.condition(c, facts, move) for c in condition.any)
        value = self.concept(condition.concept, facts, move)
        operation = condition.comparison
        if operation == "true": return bool(value)
        if operation == "false": return not value
        if operation == "at_least": return value >= condition.value
        if operation == "at_most": return value <= condition.value
        return value == condition.value

    def preference(self, preferences, facts, move=None):
        return tuple(int(self.concept(p.concept, facts, move)) * (1 if p.direction == "higher" else -1) for p in preferences)

    def matches_source(self, source, facts, move):
        if source == "legal": return True
        if source == "captures": return facts.feature("capture", move)
        if source == "checks": return facts.feature("gives_check", move)
        if source == "forcing": return facts.feature("capture", move) or facts.feature("promotion", move) or facts.feature("gives_check", move)
        if source == "quiet": return not facts.feature("capture", move) and not facts.feature("gives_check", move)
        if source == "development": return facts.feature("development", move)
        facts.read()
        return facts.board.piece_type_at(move.from_square) == chess.KING

    def candidates(self, spec, facts, *, first=False, root=False):
        ranked = []
        for move in facts.legal():
            if not self.matches_source(spec.source, facts, move) or not self.condition(spec.where, facts, move):
                continue
            value = self.preference(spec.order, facts, move)
            facts.meter.charge("comparison", max(1, len(ranked)))
            ranked.append((value, move))
            if root:
                self.available = sorted(ranked, key=lambda item: item[0], reverse=True)
            if first: break
        # Stable ties use UCI order. Every legal move is eligible for recognition;
        # breadth limits apply only AFTER the declared ranking.
        ranked.sort(key=lambda item: item[0], reverse=True)
        self.trace.append({"event": "candidates", "depth": facts.depth,
                           "legal": len(facts.legal()), "eligible": len(ranked),
                           "moves": [m.uci() for _, m in ranked[:8]]})
        return ranked

    def terminal(self, facts, preferences):
        facts.meter.charge("history", max(1, len(facts.board.move_stack)))
        result = outcome(facts.board)
        if result is None: return None
        if result.winner is None: return (0, *([0] * len(preferences)), -1)
        return (1 if result.winner == facts.me else -1, *([0] * len(preferences)), 0)

    def evaluate(self, facts, preferences):
        terminal = self.terminal(facts, preferences)
        return terminal if terminal is not None else (0, *self.preference(preferences, facts), 0)

    def search(self, facts, calculation, target, state):
        if state["nodes"] >= calculation.positions:
            raise CalculationStop
        state["nodes"] += 1
        state["max_depth"] = max(state["max_depth"], facts.depth)
        terminal = self.terminal(facts, calculation.evaluate)
        if terminal is not None: return terminal, []
        extend = False
        if state["extensions"] and facts.depth >= target and facts.depth < calculation.max_depth:
            extend = "check" in calculation.extend_on and facts.feature("in_check")
            if facts.parent and facts.incoming:
                extend = extend or ("capture" in calculation.extend_on and facts.parent.board.is_capture(facts.incoming))
                extend = extend or ("promotion" in calculation.extend_on and facts.incoming.promotion is not None)
        if facts.depth >= calculation.max_depth or (facts.depth >= target and not extend):
            return (0, *self.preference(calculation.evaluate, facts), 0), []
        own = facts.board.turn == facts.me
        spec = calculation.candidates if own else calculation.replies
        # A side in check must consider legal evasions even if its usual source
        # or filter would omit them. Ordering is still authored and charged.
        if facts.feature("in_check"):
            spec = spec.model_copy(update={"source": "legal", "where": None})
        # Candidate recognition is from the mover's perspective; leaf
        # evaluation remains from the root player's perspective.
        mover_facts = facts.view(facts.board.turn)
        ranked = self.candidates(spec, mover_facts)
        width = calculation.width if own else calculation.reply_width
        chosen = ranked[:width]
        state["omitted"] += max(0, len(ranked) - len(chosen))
        if not chosen:
            return (0, *self.preference(calculation.evaluate, facts), 0), []
        best, line = None, []
        for _, move in chosen:
            value, tail = self.search(facts.child(move), calculation, target, state)
            facts.meter.charge("comparison")
            if best is None or (value > best if own else value < best):
                best, line = value, [move.uci(), *tail]
        return best, line

    def calculate(self, ranked, calculation, root):
        roots = ranked[:calculation.width]
        state = {"nodes": 0, "max_depth": 0, "omitted": max(0, len(ranked) - len(roots)), "extensions": False}
        self.calculation = {"id": calculation.id, "completed_depth": 0, "requested_depth": calculation.depth,
                            "selective": True, "positions": 0, "max_depth": 0, "omitted_candidates": 0,
                            "line": [], "stop": None, "extensions_completed": None}
        complete = None
        # A completed shallower comparison remains the incumbent when a deeper
        # pass stops. Never compare a half-searched move to a completed one.
        try:
            passes = [(depth, False) for depth in range(2, calculation.depth + 1)]
            if calculation.extend_on and calculation.max_depth > calculation.depth:
                passes.append((calculation.depth, True))
                self.calculation["extensions_completed"] = False
            for target, extensions in passes:
                state["extensions"] = extensions
                rows = []
                for _, move in roots:
                    value, line = self.search(root.child(move), calculation, target, state)
                    rows.append((value, move, [move.uci(), *line]))
                rows.sort(key=lambda row: row[1].uci())
                rows.sort(key=lambda row: row[0], reverse=True)
                complete = rows
                self.calculation.update(completed_depth=target, line=rows[0][2])
                if extensions: self.calculation["extensions_completed"] = True
                self.search_incumbent = [(row[0], row[1]) for row in rows]
        except CalculationStop:
            self.calculation["stop"] = "calculation_positions"
        except Stop:
            self.calculation["stop"] = root.meter.stop_reason
            raise
        finally:
            self.calculation.update(positions=state["nodes"], max_depth=state["max_depth"], omitted_candidates=state["omitted"])
        if complete is not None:
            return [(row[0], row[1]) for row in complete]
        return roots

    def decide(self, board):
        cfg = self.settings
        meter = Meter(cfg.work_per_move, cfg.imagined_positions, time.monotonic() + cfg.move_timeout)
        root = Facts(board.copy(stack=True), board.turn, meter)
        self.trace, self.available, self.search_incumbent, self.calculation = [], [], [], None
        fallback, active, selected, status, error = None, None, [], "no_rule", None
        try:
            if not board.is_valid(): raise ValueError("invalid chess position")
            if outcome(board) is not None:
                return Decision(None, None, "terminal", [], meter.report(), [])
            legal = root.legal()
            fallback = legal[0]
            for rule in self.policy.rules:
                self.available, self.search_incumbent = [], []
                self.trace.append({"event": "rule", "id": rule.id})
                if not self.condition(rule.when, root): continue
                active = rule.id
                ranked = self.candidates(rule.candidates, root, first=rule.choose == "first", root=True)
                if not ranked: continue
                if rule.choose == "calculate":
                    ranked = self.calculate(ranked, self.calculations[rule.calculation], root)
                selected = [m for value, m in ranked if value == ranked[0][0]]
                status = "selected"
                break
        except Stop:
            status = "wall_timeout" if meter.stop_reason == "wall_timeout" else "budget_stop"
            ranked = self.search_incumbent or self.available
            selected = [m for value, m in ranked if value == ranked[0][0]] if ranked else []
        except (ValueError, KeyError, TypeError) as exc:
            status, error = "invalid_procedure", f"{type(exc).__name__}: {exc}"
        if status in ("wall_timeout", "invalid_procedure"):
            selected, fallback = [], None
        move = selected[0] if selected else fallback
        rule = active if selected else None
        self.trace.append({"event": "decision", "move": move.uci() if move else None, "rule": rule,
                           "status": status, "fallback": not bool(selected)})
        return Decision(move.uci() if move else None, rule, status, [m.uci() for m in selected] or ([fallback.uci()] if fallback else []),
                        meter.report(), self.trace, self.calculation, error)
