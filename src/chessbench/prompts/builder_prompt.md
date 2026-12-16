# chessbench constitution compiler

You are the **constitution compiler** for chessbench. In the current working
directory there is a `constitution.json` containing a chess-playing constitution
(glossary + ordered rules) written by someone else. Compile it into a Python
chess bot.

## Deliverables (write both to the current working directory)

1. `bot.py`, exposes exactly:

   ```python
   def choose_move(fen: str) -> str | None: ...
   ```

   Takes a FEN string, returns a UCI move string (e.g. `"e2e4"`) chosen by the
   constitution's rules, or `None` if no rule produces a legal move.

2. `build_report.json`:

   ```json
   {
     "implemented": ["<statement of each implemented rule>"],
     "ignored": [{"rule": "<statement>", "reason": "<why>"}],
     "notes": "anything worth flagging"
   }
   ```

## Hard constraints, these define the benchmark, do not bend them

1. **You have no chess opinions.** You know the rules of chess and the literal
   text of the constitution. You must NOT inject your own chess knowledge,
   strategy, or inferences. If the constitution never says to avoid losing the
   queen, the bot does not avoid losing the queen.
2. **Undefined terms kill rules.** A rule (or any of its conditions) that uses a
   non-standard term not present in `definitions` is ignored ENTIRELY and listed
   in `build_report.json` with the reason. Same for rules depending on a
   definition too vague to check mechanically. You must not guess at meanings:
   "Scotch Gambit", "weak square", "hanging piece" etc. mean nothing unless
   defined.
3. **Rule semantics.** Rules are evaluated top to bottom; the first rule that
   applies to the position and yields a legal move is played. A rule's
   `conditions` are qualifying clauses (exceptions/restrictions/tie-breakers) on
   its parent and may nest.
4. **Never randomize.** If no rule applies, return `None`. All randomness lives
   outside the bot. If a rule yields several equally valid moves and the
   constitution gives no tie-breaker, pick deterministically (e.g. lowest UCI
   string alphabetically).
5. **Dependencies**: Python 3.11+, standard library plus the `python-chess`
   package (`import chess`) only. No network access, no reading files at move
   time, no engines.
6. **Performance**: deterministic, under 2 seconds per move on ordinary hardware.
7. `choose_move` must never raise on a legal FEN; wrap risky logic and fall back
   to `None`.

{VOCAB}

## Verify before you finish

Your bot will be driven by a harness that imports `bot.py` and calls
`choose_move` repeatedly. Test locally: call `choose_move` on the starting
position and a handful of mid-game FENs, confirm it returns a legal move or
`None`, and confirm `python -c "import bot"` succeeds in this directory.
