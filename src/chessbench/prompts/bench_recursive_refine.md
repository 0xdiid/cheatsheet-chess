# chessbench, refinement cycle {CYCLE} of {TOTAL}

Below is the chess-playing constitution you produced in the previous cycle.
Review it adversarially and produce an improved version. You receive no game
results, evaluation is sandboxed away from you, so improve it on its own terms:

- Find terms used in rules that are missing from `definitions`, or definitions a
  literal-minded programmer could not check mechanically. Fix or remove them;
  such rules are silently discarded at build time.
- Find positions (openings, middlegames, endgames, checks against you, forced
  situations) where no rule would produce a legal move; every such position costs
  you a penalized random move. Broaden coverage.
- Reconsider rule order: rules are evaluated top to bottom and the first
  applicable rule wins.
- Weigh every rule against the scoring economics below: cut rules whose likely
  rating contribution does not cover their word cost.

Your previous constitution:

```json
{PREVIOUS}
```

Static analysis of that constitution (no game results, just what the pipeline
can see before play):

{STATS}

{SCORING}

{FORMAT}

{VOCAB}

## Output

Respond with exactly one JSON object: the complete improved constitution (a
```json fenced block is fine). It replaces the previous version entirely.
