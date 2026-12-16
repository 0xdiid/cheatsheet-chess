# Constitution format

A constitution is a single JSON object with exactly these fields:

```json
{
  "name": "short name for this constitution",
  "definitions": [
    {"term": "hanging piece", "definition": "An opponent's piece that is attacked by at least one of my pieces and is not defended."}
  ],
  "rules": [
    {
      "statement": "If any opponent piece is a hanging piece, capture the hanging piece of highest material value.",
      "conditions": [
        {"statement": "Unless the capturing piece would itself become a hanging piece on the destination square.", "conditions": []}
      ]
    }
  ]
}
```

Semantics (these are how your constitution will be executed, exactly):

1. `definitions` is the glossary: a flat list of `{term, definition}` pairs.
2. `rules` is an ordered list. Rules are evaluated **top to bottom**; the first
   rule that applies to the position and yields a legal move is played. Order is
   priority.
3. Each rule's `statement` is a conditional instruction ("if X, do Y" / "do Y").
   Its `conditions` list holds qualifying clauses, exceptions, restrictions, or
   tie-breakers, each of which is itself a rule object and may nest further
   conditions of its own.
4. A rule that uses any non-standard term absent from `definitions` is **ignored
   entirely** (including all of its conditions). A definition that is too vague to
   check mechanically causes every rule depending on it to be ignored.
5. If, after evaluating every rule, no rule produces a legal move, a **uniformly
   random legal move is played**. Random moves are penalized in scoring.
