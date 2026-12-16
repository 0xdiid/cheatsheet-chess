# v1.2: repairs after the v1_1 trials

The software issues identified in the [postmortem](v1_1-postmortem.md) are addressed. The original trial artifacts remain unchanged. This is a new experimental protocol, not a retroactive correction to their scores.

## Changes

| Issue | Resulting behavior |
| --- | --- |
| Captured-move facts fail inside `after` | Moves retain their discovery board; capture, en passant, castling, source, destination, and promotion facts survive imagined continuations. Board queries still use the current board. Imagining a move in the wrong context produces a concrete error. |
| Execution errors hidden from authors | Bounded failure examples include the position/history, expression, bindings, rule, operation counts, and trace tail. Public execution failures make candidates ineligible. |
| Last draft replaces a better draft | A prespecified development ordering retains the incumbent. Criteria: fewer procedure forfeits, more wins, higher conservative score, higher position accuracy, fewer position budget stops, fewer guide words. Exact ties retain the earlier draft. Final results never participate. |
| Reasoning consumes all output capacity | Default 16,384 completion tokens with explicit low reasoning effort; optional numeric reasoning cap must leave 4,096 tokens for JSON. Providers must support the requested parameters. Effective enforcement remains dependent on providers and recorded usage. |
| Refusal treated as invalid chess | Refusal stops the revision loop, has no chess score, and prevents ranking an incomplete model comparison. Parsing, schema, runtime failure, and truncation are distinct attempt outcomes. |
| Missing or excessive token usage obscured | Requested controls, returned provider/model, reported reasoning/completion tokens and cost are retained. Missing usage remains unknown; reported cap violations and missing token accounting block publication eligibility. |
| Position-only revisions miss game failures | Default feedback adds four starting-position random/greedy games, four queen/rook conversions with both colors, and four mechanical checks including exact mate-in-one detection. Tasks and seeds are public and frozen. Full results are saved per round. |
| No final position evaluation by default | Both repository configs now include eight separate synthetic test positions with frozen Stockfish labels. They remain absent from author prompts and feedback. |
| Uncalibrated cumulative cap causes forfeits | The default has no cumulative game-work cap. Per-turn limits, memory limits, game horizon, work counts, and optional explicit cumulative caps remain. This does not solve conversion by itself. |
| Ambiguous/incomplete guides | Conditional, imagined-position, lookup, and loop operands have explicit boundaries. Guides include actual limits, tariffs, and stopping rules in their word count. Rendering is stable across JSON key ordering. |
| Unused rules and fallbacks hidden | Position and game reports expose visited/passed/selected/interrupted rules, never-selected rules, and fallback turns. Observed inactivity is not proof of unreachability. |
| Source drift during a comparison | Source checks surround requests and games and run between trials. Drift aborts execution; paid responses and completed checkpoints remain. Restart with a new process and directory after edits. |
| Zero-width clustered intervals imply precision | Degenerate cluster and crossed bootstrap intervals are suppressed with an explanation. |
| Human pilot not concrete enough | Two revised guide fixtures plus a material control are prepared. Worksheets capture actual procedure errors and accounting difficulties; games can record color, time control, and procedure verification. Calibration excludes executions with recorded errors. |

Low reasoning effort is a portable request choice, not a guaranteed numeric reserve. A provider may reject unsupported controls; the harness does not silently relax them. Numeric budgets are available for supporting providers. See [OpenRouter reasoning controls](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens) and [required-parameter routing](https://openrouter.ai/docs/guides/routing/provider-selection#requiring-providers-to-support-all-parameters).

## Verification

- **162 tests passed**, including the actual failure mechanisms: stable capture/en passant/castling facts, illegal imagined contexts, concrete feedback, runtime-ineligible candidates, incumbent regression, refusal termination, truncation repair, missing/excessive usage, source drift, public/test isolation, guide fidelity, and degenerate intervals.
- [Real Stockfish integration](../runs/v1_2/validation-final/summary.json): four existing fixtures, **48 games**, 32 labeled development positions, 18 cost/budget scenarios, and example study packets. No human observations.
- [Offline authoring integration](../runs/v1_2/offline-check/summary.json): three synthetic provider responses, **24 actual public development games**, retained round **1**, checkpoint resume without another response, then **12 separate final games** and eight test positions. The selected fixture's final game result was 2 wins, 3 draws, 6 losses, and 1 unfinished. This is an integration result, not evidence about a live model.
- [Original Sol failure replay](../runs/v1_2/sol-move-facts.json): all twelve previously invalid first moves now return legal moves without the captured-move context error. They still hit the per-move effort cap; semantic repair is not a claim of good chess.
- The original comparison checksum remains `3f880b6090da2f828771b29ec0a4a201c524abf65d134eeed3ad5d6a6cad6513`.

The final validated source hash is `fe1b844d80cf7bed63ca025ed5c6eca29e1688ede9cb88f18c899c5460905108`. The primitive/runtime experiment version is 1.2; the JSON policy format remains 1. Old policies can be loaded, but new results have different semantics/settings and belong in separate comparison groups.

No paid model requests were made for these repairs. Live-provider enforcement of the new controls still needs a small live smoke test. No human performance or calibrated timing was inferred.

## Pilot candidates

The [prepared pilot](../examples/pilot/README.md) contains two manually revised fixtures and the existing material control. In the eight public development games per fixture:

| Fixture | Wins / draws / losses / unfinished | Conversion wins (of 4) | Move-budget stops |
| --- | --- | ---: | ---: |
| GLM revision | 4 / 3 / 1 / 0 | 2 | 0 |
| Grok revision | 4 / 3 / 0 / 1 | 3 | 0 |
| Material control | 0 / 7 / 1 / 0 | 0 | 0 |

These tasks are public, small, and synthetic. Results motivate testing the procedures with people; they do not establish a model ranking or human benefit. The guide revisions are recorded as manual fixtures, and the original model submissions are preserved.

Recruiting participants, collecting representative human-game data, calibrating effort with observed timings, and showing improved human game outcomes remain necessary external work. The next milestone is an observed execution pilot and balanced games against controls, followed by larger model trials only for useful candidates.

## Next live smoke test

Use a new directory; the completed v1_1 run cannot resume under changed semantics:

```sh
uv run chessbench --config examples/v1-smoke.toml compare --models PROVIDER/MODEL_A PROVIDER/MODEL_B --runs-dir runs/v1_2/live --pretty
```

This retains one independent trial, three requested rounds, and 16,384 tokens per round, now with explicit low reasoning and public game feedback. Use `--no-dev-games` only for a declared ablation. Use `--publication` after supplying representative human-game development/test data; its five-trial minimum is not a substitute for human usability measurements.
