# chessbench (tool-assisted), refinement cycle {CYCLE} of {TOTAL}

The chess-playing constitution you produced in the previous cycle is in
`constitution.json` in the current working directory. Review it adversarially
and produce an improved version. You receive no game results, evaluation is
sandboxed away from you, so improve it on its own terms.

{NOTE}

Remember how the constitution is used: a separate, literal-minded programmer,
forbidden from applying any chess judgment, turns it into a bot. You have your
normal tools (shell, files, scratch scripts); use them to check the
constitution mechanically rather than by eye, e.g.:

- Script a literal reading of your own rules and probe it across many positions
  (openings, middlegames, endgames, checks against you, forced situations).
  Every position where no rule produces a legal move costs you a penalized
  random move. Broaden coverage.
- Verify each definition is mechanically checkable from the board state alone.
  Terms used in rules but missing from `definitions`, or defined too vaguely to
  check, get their rules silently discarded at build time.
- Reconsider rule order: rules are evaluated top to bottom and the first
  applicable rule wins.
- Weigh every rule against the scoring economics below: cut rules whose likely
  rating contribution does not cover their word cost.

Static analysis of the previous constitution (no game results, just what the
pipeline can see before play):

{STATS}

{SCORING}

{FORMAT}

{VOCAB}

## Output

Overwrite `constitution.json` with the complete improved constitution (a single
JSON object). It replaces the previous version entirely. Only that file is
scored.
