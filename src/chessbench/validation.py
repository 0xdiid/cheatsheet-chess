"""Constitution validation.

Structural validation is done by the pydantic schema. This module adds a
best-effort *lint* that flags likely-undefined jargon. It is advisory only;
the authoritative undefined-term judgment is made by the builder agent, which
reads rules with full context. The lint exists so `chessbench validate` can give
authors fast feedback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schema import Constitution, Rule

# Common chess jargon that is NOT part of the formal rules of chess and
# therefore requires a glossary definition. Matched case-insensitively as
# whole words/phrases inside rule statements.
JARGON = [
    "outpost", "fianchetto", "gambit", "sicilian", "scotch", "ruy lopez",
    "caro-kann", "french defense", "italian game", "london system",
    "fork", "pin", "pinned", "skewer", "hanging", "en prise", "battery",
    "material", "point value", "points", "development", "developed", "develop",
    "center", "central", "tempo", "initiative", "king safety", "activity",
    "active", "passive", "weak square", "strong square", "hole",
    "opening", "middlegame", "endgame", "pawn structure", "doubled pawn",
    "isolated pawn", "backward pawn", "passed pawn", "open file", "half-open",
    "zugzwang", "prophylaxis", "sacrifice", "exchange", "blunder",
    "good bishop", "bad bishop", "space", "blockade", "luft",
]


@dataclass
class LintWarning:
    rule_path: str  # e.g. "rules[2].conditions[0]"
    statement: str
    term: str

    def __str__(self) -> str:
        return f'{self.rule_path}: "{self.term}" looks undefined, statement: {self.statement!r}'


def _walk(rules: list[Rule], prefix: str):
    for i, rule in enumerate(rules):
        path = f"{prefix}[{i}]"
        yield path, rule
        yield from _walk(rule.conditions, f"{path}.conditions")


def lint(constitution: Constitution) -> list[LintWarning]:
    defined = constitution.terms()
    # Also treat every word of every defined term as covered, so defining
    # "material value" covers statements saying "material".
    defined_words = set()
    for term in defined:
        defined_words.update(term.split())

    warnings: list[LintWarning] = []
    for path, rule in _walk(constitution.rules, "rules"):
        statement_lower = rule.statement.lower()
        for term in JARGON:
            if term in defined or term in defined_words:
                continue
            if re.search(rf"\b{re.escape(term)}(?:e?s)?\b", statement_lower):
                warnings.append(LintWarning(path, rule.statement, term))
    return warnings
