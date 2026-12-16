"""Typed, bounded declarative chess procedures and semantic validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Type = Literal["number", "bool", "square", "piece", "color", "move"]
PIECES = ("none", "pawn", "knight", "bishop", "rook", "queen", "king")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Expr(Strict):
    op: Literal[
        "number", "bool", "square", "piece", "color", "var", "call",
        "add", "sub", "mul", "min", "max", "abs", "eq", "lt", "le",
        "and", "or", "not", "if", "lookup", "from", "to", "promotion",
        "piece_at", "ours", "theirs", "rank", "file", "attacked", "attacks",
        "capture", "captured", "castles", "check", "mate", "stalemate",
        "repetitions", "move_occurrences", "after", "any_square", "sum_squares",
        "any_move",
    ]
    args: list["Expr"] = Field(default_factory=list, max_length=8)
    value: int | bool | str | None = None
    name: str | None = Field(default=None, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
    limit: int | None = Field(default=None, ge=1, le=218)
    values: dict[str, int] | None = None


class Parameter(Strict):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
    type: Type


class Definition(Strict):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
    term: str = Field(min_length=1, max_length=80)
    parameters: list[Parameter] = Field(default_factory=list, max_length=4)
    returns: Type
    body: Expr


class Shortlist(Strict):
    size: int = Field(ge=1, le=8)
    by: Expr


class Rule(Strict):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    when: Expr = Field(default_factory=lambda: Expr(op="bool", value=True))
    source: Literal["legal", "captures", "pawn", "knight", "bishop", "rook", "queen", "king"] = "legal"
    scan_limit: int = Field(default=40, ge=1, le=218)
    select: Literal["best", "first"] = "best"
    where: Expr = Field(default_factory=lambda: Expr(op="bool", value=True))
    shortlist: Shortlist | None = None
    prefer: Expr = Field(default_factory=lambda: Expr(op="number", value=0))


# Every fixed-arity primitive has one public type signature. No chess strategy
# or material values are supplied here. Bool is never accepted as a number.
SIGNATURES: dict[str, tuple[tuple[str, ...], str]] = {
    **{op: (("number", "number"), "number") for op in ("add", "sub", "mul", "min", "max")},
    "abs": (("number",), "number"),
    **{op: (("number", "number"), "bool") for op in ("lt", "le")},
    **{op: (("bool", "bool"), "bool") for op in ("and", "or")},
    "not": (("bool",), "bool"),
    "from": (("move",), "square"), "to": (("move",), "square"),
    "promotion": (("move",), "piece"), "piece_at": (("square",), "piece"),
    "ours": (("square",), "bool"), "theirs": (("square",), "bool"),
    "rank": (("square", "color"), "number"), "file": (("square",), "number"),
    "attacked": (("square", "color"), "bool"),
    "attacks": (("square", "square"), "bool"),
    "capture": (("move",), "bool"), "captured": (("move",), "piece"),
    "castles": (("move",), "bool"),
    **{op: ((), "bool") for op in ("check", "mate", "stalemate")},
    "repetitions": ((), "number"), "move_occurrences": (("move", "number"), "number"),
}


class Policy(Strict):
    format_version: Literal[1]
    name: str = Field(min_length=1, max_length=100)
    definitions: list[Definition] = Field(default_factory=list, max_length=32)
    rules: list[Rule] = Field(min_length=1, max_length=32)
    fallback: Literal["first_legal", "none"] = "first_legal"
    on_budget: Literal["best_completed", "fallback"] = "best_completed"
    tie_break: Literal["source_destination_promotion"] = "source_destination_promotion"

    @model_validator(mode="after")
    def semantics(self):
        definitions = {d.id: d for d in self.definitions}
        if len(definitions) != len(self.definitions):
            raise ValueError("definition IDs must be unique")
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("rule IDs must be unique")
        nodes = 0

        def infer(e: Expr, scope: dict[str, str], stack=(), depth=0, imagined=0) -> str:
            nonlocal nodes
            nodes += 1
            if nodes > 10000 or depth > 24 or imagined > 3:
                raise ValueError("expanded procedure exceeds 10000 nodes, depth 24, or 3 imagined plies")
            allowed_fields = {"op", "args"}
            if e.op in ("number", "bool", "square", "piece", "color"):
                allowed_fields.add("value")
            if e.op in ("var", "call", "any_square", "sum_squares", "any_move"):
                allowed_fields.add("name")
            if e.op == "any_move":
                allowed_fields.add("limit")
            if e.op == "lookup":
                allowed_fields.add("values")
            extras = {f for f in e.model_fields_set - allowed_fields if getattr(e, f) is not None}
            if extras:
                raise ValueError(f"{e.op}: unused fields {sorted(extras)}")

            def arity(n):
                if len(e.args) != n:
                    raise ValueError(f"{e.op} requires {n} arguments")

            def child(arg, local=None, extra=0):
                return infer(arg, scope if local is None else local, stack, depth + 1, imagined + extra)

            if e.op in ("number", "bool", "square", "piece", "color"):
                arity(0)
                valid = {
                    "number": type(e.value) is int and abs(e.value) <= 100000,
                    "bool": type(e.value) is bool,
                    "square": type(e.value) is str and e.value in [f"{f}{r}" for f in "abcdefgh" for r in range(1, 9)],
                    "piece": e.value in PIECES,
                    "color": e.value in ("me", "opponent", "white", "black"),
                }
                if not valid[e.op]:
                    raise ValueError(f"invalid {e.op} literal: {e.value!r}")
                return e.op
            if e.op == "var":
                arity(0)
                if e.name not in scope:
                    raise ValueError(f"unknown variable {e.name!r}")
                return scope[e.name]
            if e.op == "call":
                if e.name not in definitions:
                    raise ValueError(f"undefined concept {e.name!r}")
                if e.name in stack:
                    raise ValueError(f"cyclic definitions: {' -> '.join((*stack, e.name))}")
                d = definitions[e.name]
                arity(len(d.parameters))
                for arg, param in zip(e.args, d.parameters):
                    if child(arg) != param.type:
                        raise ValueError(f"{e.name}.{param.name} expects {param.type}")
                return infer(d.body, {p.name: p.type for p in d.parameters}, (*stack, e.name), depth + 1, imagined)
            if e.op in ("any_square", "sum_squares", "any_move"):
                arity(1)
                if not e.name or e.name in scope:
                    raise ValueError("bound variable must be named and must not shadow another variable")
                if e.op == "any_move" and e.limit is None:
                    raise ValueError("any_move requires an explicit scan limit")
                typ = "number" if e.op == "sum_squares" else "bool"
                if child(e.args[0], {**scope, e.name: "move" if e.op == "any_move" else "square"}) != typ:
                    raise ValueError(f"{e.op} body must return {typ}")
                return typ
            if e.op == "after":
                arity(2)
                if child(e.args[0]) != "move":
                    raise ValueError("after requires a legal move in the current hypothetical position")
                return child(e.args[1], extra=1)
            if e.op == "if":
                arity(3)
                if child(e.args[0]) != "bool":
                    raise ValueError("if condition must be bool")
                left, right = child(e.args[1]), child(e.args[2])
                if left != right:
                    raise ValueError("if branches must have the same type")
                return left
            if e.op == "eq":
                arity(2)
                if child(e.args[0]) != child(e.args[1]):
                    raise ValueError("eq arguments must have the same type")
                return "bool"
            if e.op == "lookup":
                arity(1)
                if child(e.args[0]) != "piece" or e.values is None or set(e.values) != set(PIECES):
                    raise ValueError("lookup requires a piece and an explicit value for all seven piece types including none")
                if any(type(v) is not int or abs(v) > 100000 for v in e.values.values()):
                    raise ValueError("lookup values must be integers within +/-100000")
                return "number"
            expected, result = SIGNATURES[e.op]
            arity(len(expected))
            for arg, typ in zip(e.args, expected):
                if child(arg) != typ:
                    raise ValueError(f"{e.op} expects {expected}")
            return result

        for d in self.definitions:
            if len({p.name for p in d.parameters}) != len(d.parameters):
                raise ValueError(f"{d.id}: duplicate parameter names")
            if infer(d.body, {p.name: p.type for p in d.parameters}, (d.id,)) != d.returns:
                raise ValueError(f"{d.id}: declared return type disagrees with body")
        for r in self.rules:
            if r.select == "first" and (r.shortlist is not None or r.prefer != Expr(op="number", value=0)):
                raise ValueError(f"{r.id}: first selection cannot have a shortlist or scoring preference")
            if infer(r.when, {}) != "bool" or infer(r.where, {"move": "move"}) != "bool":
                raise ValueError(f"{r.id}: when and where must be boolean")
            for e in [r.prefer] + ([r.shortlist.by] if r.shortlist else []):
                if infer(e, {"move": "move"}) != "number":
                    raise ValueError(f"{r.id}: preferences must return numbers")
        return self


def load_policy(path: Path) -> Policy:
    data = json.loads(Path(path).read_text())
    if "constitution" in data:
        data = data["constitution"]
    return Policy.model_validate(data)
