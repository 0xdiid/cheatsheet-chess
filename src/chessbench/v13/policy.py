"""Small, typed thinking procedures; ordering replaces arbitrary weighted scores."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Condition(Strict):
    concept: str | None = Field(default=None, max_length=48)
    comparison: Literal["true", "false", "at_least", "at_most", "equal"] = "true"
    value: int | None = Field(default=None, ge=-100, le=100)
    all: list["Condition"] = Field(default_factory=list, max_length=8)
    any: list["Condition"] = Field(default_factory=list, max_length=8)


class Preference(Strict):
    concept: str = Field(max_length=48)
    direction: Literal["higher", "lower"] = "higher"


class Definition(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=64)
    condition: Condition


class Candidates(Strict):
    source: Literal["legal", "checks", "captures", "forcing", "quiet", "king", "development"] = "legal"
    where: Condition | None = None
    order: list[Preference] = Field(default_factory=list, max_length=6)


class Calculation(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=64)
    candidates: Candidates = Field(default_factory=Candidates)
    replies: Candidates = Field(default_factory=Candidates)
    width: int = Field(default=3, ge=1, le=8)
    reply_width: int = Field(default=2, ge=1, le=8)
    depth: int = Field(default=3, ge=2, le=7)
    max_depth: int = Field(default=5, ge=2, le=7)
    extend_on: list[Literal["check", "capture", "promotion"]] = Field(default_factory=lambda: ["check", "capture"], max_length=3)
    positions: int = Field(default=96, ge=8, le=4096)
    evaluate: list[Preference] = Field(min_length=1, max_length=6)


class Rule(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    when: Condition | None = None
    candidates: Candidates = Field(default_factory=Candidates)
    choose: Literal["first", "rank", "calculate"] = "rank"
    calculation: str | None = None


class Constitution(Strict):
    format_version: Literal["1.3"] = "1.3"
    name: str = Field(min_length=1, max_length=80)
    definitions: list[Definition] = Field(default_factory=list, max_length=12)
    calculations: list[Calculation] = Field(default_factory=list, max_length=4)
    rules: list[Rule] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def validate_procedure(self):
        from .vocabulary import CATALOG

        definitions = {d.id: d for d in self.definitions}
        calculations = {c.id: c for c in self.calculations}
        if len(definitions) != len(self.definitions) or len(calculations) != len(self.calculations):
            raise ValueError("definition and calculation IDs must be unique")
        if len({r.id for r in self.rules}) != len(self.rules):
            raise ValueError("rule IDs must be unique")
        if definitions.keys() & CATALOG.keys():
            raise ValueError("custom definitions must not replace shared vocabulary")
        expanded_nodes = 0

        def concept(name, context, stack=()):
            if name in definitions:
                if name in stack:
                    raise ValueError("cyclic definition: " + " -> ".join((*stack, name)))
                check(definitions[name].condition, context, (*stack, name))
                return "bool"
            if name not in CATALOG:
                raise ValueError(f"unknown concept {name!r}; use the published vocabulary")
            item = CATALOG[name]
            if item["context"] == "move" and context == "position":
                raise ValueError(f"{name} needs a candidate move; unavailable in a rule trigger or leaf evaluation")
            return item["type"]

        def check(condition, context, stack=(), depth=0):
            nonlocal expanded_nodes
            expanded_nodes += 1
            if expanded_nodes > 4096:
                raise ValueError("expanded conditions exceed 4096 nodes")
            if depth > 8 or len(stack) > 8:
                raise ValueError("conditions and definitions may nest at most eight levels")
            if sum((condition.concept is not None, bool(condition.all), bool(condition.any))) != 1:
                raise ValueError("condition must contain exactly one of concept, all, or any")
            if condition.concept:
                typ = concept(condition.concept, context, stack)
                if typ == "bool" and (condition.comparison not in ("true", "false") or condition.value is not None):
                    raise ValueError(f"{condition.concept} is boolean; use true/false without a value")
                if typ == "number" and (condition.comparison in ("true", "false") or condition.value is None):
                    raise ValueError(f"{condition.concept} is numeric; supply a comparison and value")
            else:
                if condition.comparison != "true" or condition.value is not None:
                    raise ValueError("all/any conditions cannot have a comparison or value")
                for child in condition.all + condition.any:
                    check(child, context, stack, depth + 1)

        def preferences(items, context):
            if len({p.concept for p in items}) != len(items):
                raise ValueError("a preference list must not repeat concepts")
            for p in items:
                concept(p.concept, context)

        def candidates(spec):
            if spec.where:
                check(spec.where, "move")
            preferences(spec.order, "move")

        for d in self.definitions:
            check(d.condition, "move", (d.id,))
        for c in self.calculations:
            if c.depth > c.max_depth:
                raise ValueError("calculation depth must not exceed max_depth")
            if len(set(c.extend_on)) != len(c.extend_on):
                raise ValueError("extension conditions must be unique")
            candidates(c.candidates)
            candidates(c.replies)
            if c.replies.source != "legal" or c.replies.where is not None:
                raise ValueError("replies must admit every legal move before ordering and shortlisting")
            preferences(c.evaluate, "position")
        used = set()
        for r in self.rules:
            if r.when:
                check(r.when, "position")
            candidates(r.candidates)
            if r.choose == "first" and r.candidates.order:
                raise ValueError("first-match rules do not rank candidates; omit order or use rank")
            if r.choose == "calculate":
                if r.calculation not in calculations:
                    raise ValueError(f"{r.id}: name an existing calculation")
                used.add(r.calculation)
            elif r.calculation is not None:
                raise ValueError("only calculate rules can name a calculation")
        if calculations.keys() != used:
            raise ValueError("every calculation must be used by a rule")
        return self


def load(path: Path) -> Constitution:
    data = json.loads(Path(path).read_text())
    if "constitution" in data:
        data = data["constitution"]
    return Constitution.model_validate(data)
