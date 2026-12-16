# Local validation, September 9, 2026

The implementation passes **126 tests**. A real Stockfish integration run completed **48 games**, labelled **32 synthetic positions** in two search passes, checked **18 cost/budget scenarios**, and prepared **12 example participant packets** with six positions each. The same command resumed successfully against the frozen manifests. Build, trace, and diagnostic commands were also exercised through the installed CLI.

The runtime source fingerprint for this run is `c9d384898866f75541301d956e68367538f2e02c251b89eed127ebed4e330e8a`. Python package version is 0.2.0; the executable-constitution format and primitive library are v1. The original v0 archive checksum was verified against its 81-file inventory.

## What the fixture games showed

Each constitution played four games against each of random, greedy, and Stockfish limited to its nominal 1320 setting at depth 6. Colors were paired. The budget was 3,000 provisional work units per move and 120,000 per game. The ply limit was 200; none of these games was truncated. Stockfish's nominal setting does not make these human-rated games.

| Constitution | Guide words | Wins / draws / losses | Game score | Position accuracy |
| --- | ---: | --- | ---: | ---: |
| Immediate material | 401 | 1 / 7 / 4 | 37.5% | 46.875% |
| Four candidates | 555 | 0 / 1 / 11 | 4.167% | 31.25% |
| Ordered rules | 720 | 0 / 0 / 12 | 0% | 28.125% |
| Pawn shelter | 531 | 0 / 6 / 6 | 25% | 6.25% |

Game score gives a win one point and a draw half a point. Position accuracy is the fraction meeting the frozen label's acceptable-move criterion, including its separate treatment of mate. The exact uniform-random baseline on these synthetic positions was 5.916%. These positions are random-play integration fixtures, not a representative sample of casual play; the table is neither a model leaderboard nor evidence of benefit to people.

The four-candidate policy hit its move budget on 284 of 397 turns and exhausted its game budget in four games. At 500, 1,500, and 3,000 units, it stopped early on 32, 31, and 28 of the 32 diagnostic positions respectively. This exposes the cost of discovering and ranking the initial candidates. A small final shortlist does not imply a cheap procedure, and more elaborate examples did not outperform the material fixture in this small run.

The generated guides are operationally explicit, but some formulas and nested conditions are still demanding to read. Their word counts and execution costs do not establish that casual players can follow them. The human pilot is the next empirical test of the language and presentation.

## Artifacts and reproduction

Local artifacts are under [runs/v1/validation-20260909](../../runs/v1/validation-20260909/):

- [Summary](../../runs/v1/validation-20260909/summary.json), including fixture results and sensitivity scenarios.
- [Compatible-policy leaderboard](../../runs/v1/validation-20260909/leaderboard.json), with usability explicitly unmeasured.
- [Built guide](../../runs/v1/validation-20260909/build/guide.md) and [start-position trace](../../runs/v1/validation-20260909/start-position-trace.json). The four-candidate policy selected d2d4 using 2,426 units.
- [Example pilot protocol](../../runs/v1/validation-20260909/example-pilot/protocol.md) and participant subdirectories. IDs are placeholders; the private directory is for the facilitator.
- Baseline manifests, all 48 game histories, per-turn effort reports, Stockfish labels, and 18 separate sensitivity reports.

```sh
uv run pytest -q
uv run python scripts/smoke_v1.py --out runs/v1/validation --engine stockfish
```

Use a new output directory after changing runtime code or configuration. An unchanged run reuses completed games. Engine weakening may produce different games on a fresh run, so recorded histories are retained rather than claiming the Python seed controls every engine decision.

## External work still required

There are **zero human observations and zero live model requests** in this validation. The provider key was not configured. Authoring and failure handling were tested with controlled provider responses, not paid model calls. The packet templates contain no invented participant results.

To establish the project's central claim, collect eligible participants' comprehension, timing, and controlled game results; select PGNs representative of that population; and run model comparisons with configured provider access. Timing calibration and pilot-based sample-size planning reject insufficient observations. The Maia adapter needs a local lc0 binary and weights. Legacy Docker isolation was tested at command construction, not with a running container.
