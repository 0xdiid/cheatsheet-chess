# Execution-pilot candidates

These are **manually revised fixtures**, not new model submissions or proven teaching aids. Their provenance and policy hashes are in [candidates.json](candidates.json). The original v1_1 policies and results remain unchanged.

| Candidate | Full guide words | Purpose |
| --- | ---: | --- |
| [GLM revision](glm_revised.md) | 787 | Move actual queen promotion before generic moves, remove unused fallbacks and primitive aliases, check the full legal prefix for mate |
| [Grok revision](grok_revised.md) | 813 | Replace weighted shortlist arithmetic with bounded ordered rules, check capture safety after moving, include non-capture mates |
| [Material control](material_control.md) | 630 | Existing capture/promotion baseline, unchanged |

The guides use `examples/v1-smoke.toml`: 3,000 work units per turn, no cumulative game-work cap, 256 memory slots. Accounting instructions count toward the 1,000-word cap. A legal capture rule does not imply a safe exchange, and a low operation count does not imply that people can execute it quickly. Conversion and repetition remain questions for these candidate procedures.

The [four constructed positions](positions.json) exercise mate, rook endgames, promotion, and check evasion. They are useful for observing execution errors, not measuring representative chess strength. Prepare target-population positions separately before drawing broader conclusions.

Start with a small execution pilot, using a separate cohort for each candidate to avoid learning carryover. Record baseline ability, allocate people to cohorts before seeing outcomes, and use the same eligibility criteria and time allowance. Within each cohort, `study prepare` randomizes constitution, ordinary-advice, and unaided arms. Replace the registry template with real pseudonymous participant IDs; the repository contains no enrolled participants.

```sh
uv run chessbench --config examples/v1-smoke.toml study prepare examples/pilot/glm_revised.json --suite examples/pilot/positions.json --participants participants-glm.json --out studies/v1_2/glm --mode execution --decision-seconds 90

uv run chessbench --config examples/v1-smoke.toml study prepare examples/pilot/grok_revised.json --suite examples/pilot/positions.json --participants participants-grok.json --out studies/v1_2/grok --mode execution --decision-seconds 90

uv run chessbench --config examples/v1-smoke.toml study prepare examples/pilot/material_control.json --suite examples/pilot/positions.json --participants participants-control.json --out studies/v1_2/material --mode execution --decision-seconds 90
```

Give participants only their own packet; the facilitator keeps the private directory. Track time, lookups, abandonment, chosen move/rule, actual procedure errors, and difficulties with the work/memory accounting. Set `procedure_verified` only after checking the performed steps. The facilitator supplies accounting support in this first pilot; success would establish assisted execution, not independent counting of abstract work units.

After execution, use balanced colors and identical opponents/time controls for a game phase in all arms. Record each game's color, time control, opening, result, termination, and procedure verification. Keep unfinished games separate. Do not report a benefit until actual game outcomes can be compared against controls; move agreement alone is insufficient.

```sh
uv run chessbench study analyse studies/v1_2/glm --responses responses/glm.json --out studies/v1_2/glm/results.json
uv run chessbench study calibrate studies/v1_2/glm/results.json --out studies/v1_2/glm/timing-fit.json
```

Calibration requires at least eight participants with twenty verified correct executions, excludes observations with recorded procedure errors, and holds out participants. Small pilots identify problems; they do not establish efficacy or a universal effort tariff. Use `study plan` only after collecting enough participant-level game outcomes for all arms. Refine confusing instructions before paying for a larger model sweep.

The offline integration command checks these candidates with real development games and a separate final evaluation, using synthetic provider responses:

```sh
uv run python scripts/check_v1_2.py --out runs/v1_2/offline-check
```
