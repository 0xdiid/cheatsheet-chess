# Executable constitutions

The default CLI is v1. A model submits a typed JSON procedure; a deterministic interpreter executes it and a deterministic renderer produces the same instructions as a human guide. Submitted Python, shell commands, and prose instructions are never executed.

Use `uv run chessbench ...` after `uv sync`. An existing development environment can also use `.venv/bin/python -m chessbench.cli ...`. Only authoring needs `OPENROUTER_API_KEY`. Stockfish is needed for labels and Stockfish opponents. Python-only opponents, rendering, tracing, and human-response analysis work without either service.

## Local workflow

```sh
uv run chessbench validate examples/v1/four_candidates.json
uv run chessbench build examples/v1/four_candidates.json --workspace runs/v1/guide
uv run chessbench trace examples/v1/four_candidates.json --effort-budget 3000 --out runs/v1/trace.json

# Small integration configuration; three opponent styles, four games each.
uv run chessbench --config examples/v1-smoke.toml score examples/v1/four_candidates.json --workdir runs/v1/four-candidates
uv run chessbench leaderboard --runs-dir runs/v1
```

The other examples are `material.json`, `ordered_rules.json`, and `pawn_shelter.json`. They illustrate the language; they are not claims of human usability or competitive chess strength. The pawn-shelter definition explicitly examines at most one legal opponent pawn push after our candidate move. It does not claim permanent immunity to pawn attack. The ordered example and four-candidate example adapt v0 ideas to explicit v1 semantics, rather than certifying their old LLM compilations.

### Terminal output

Use `--pretty` for readable summaries from `compare`, `leaderboard`, `score`/`evaluate`, `probe`, `validate`, and `trace`. The flag works before or after the subcommand. JSON remains the default and can be selected explicitly with `--json`.

```sh
uv run chessbench leaderboard --runs-dir runs/v1/live --pretty
uv run chessbench --pretty trace examples/v1/four_candidates.json --effort-budget 3000
uv run chessbench leaderboard --runs-dir runs/v1/live --json > leaderboard.json
```

Tables show scores as percentages, confidence intervals when available, failures, and preview/publication status. Missing values appear as `-`, distinct from zero. A pretty trace summarizes the decision, candidate scores, and operation counts; `--out` retains every trace event in JSON. Display options do not change the experiment settings or the saved artifact format. Progress messages and report locations go to stderr for commands that emit JSON results, leaving stdout parseable.

The standard tier permits a 1,000-word **rendered guide**, 1,500 provisional work units per move, and 256 live memory items. The smoke configuration uses 3,000 units per move. Both omit a cumulative game cap; set `game_effort_budget` explicitly to test one. These are experimental tiers, not estimates of human minutes. Customize `[v1]` in a TOML file; root-level settings belong to the retired legacy track. Word-limit violations are errors and never delete rules or definitions.

## Language and accounting

```sh
uv run chessbench schema --out runs/v1/policy.schema.json
```

Each rule specifies a guard, a candidate source, a finite scan limit, a filter, optional shortlisting, and either first-match selection or a numeric preference. Sources are legal moves, captures, or a named piece type. First-match rules have no numerical scoring. The first rule yielding a move wins. Human users may choose any equally preferred final candidate; the bot has a deterministic square-order tie-break.

Discovery visits source squares in alphabetical coordinate order. It finishes discovering and ordering each inspected piece's matching legal moves before truncating the candidate prefix. These discoveries and comparisons are billed even when some moves fall beyond the prefix. Shortlisting evaluates all candidates in that prefix. Square quantifiers visit at most 64 squares; move quantifiers have an explicit limit. Definitions are typed, acyclic, and bounded by an expanded-size check; hypothetical lines are limited to three plies. Invalid hypothetical moves are procedure errors, not opportunities for implicit repair.

The interpreter reserves costs before operations. If it cannot afford the next operation, it follows the submitted stopping rule and retains only fully evaluated final candidates. Restoring an imagined move is reserved along with playing it, so exhaustion cannot corrupt the board. All arithmetic, comparisons, observations, failed predicates, concept calls, storage, and hypothetical positions pass through this interpreter. The operation vector, peak memory, and maximum imagined depth are recorded alongside the provisional scalar cost. Interpreter bookkeeping and the bot-only final tie-break do not grant additional strategic information.

Rules receive complete game history. An initial FEN with no moves has no earlier history. There is no implicit memory between games. Available draw claims are automatically taken by the game referee; both players use that same published convention. A missing policy move, invalid procedure, exhausted game budget, or real wall-clock timeout loses the game. A successfully returned move after an intentional effort stop is valid. There are no random referee moves in v1.

## Data and labels

The bundled `examples/data/synthetic/` suites contain seeded random-play fixtures, **not representative human data**. Frozen `development.labels.json` supplies local authoring feedback and `test.labels.json` supplies final position evaluation; their checksums, engine identities, and search budgets are retained. Use these fixtures to check integration. Import a local PGN sample appropriate to the target population for actual measurement. Keep that population and its time controls in the dataset provenance. [Lichess provides public PGN exports](https://database.lichess.org/); decompress and select the desired population before importing.

```sh
uv run chessbench suite import-pgn games.pgn --out datasets/casual --per-game 8 --min-ply 12 --seed 7 --min-rating 800 --max-rating 1400 --min-base-seconds 300 --max-games 2000
uv run chessbench suite check datasets/casual/development.json datasets/casual/test.json

uv run chessbench label --suite datasets/casual/development.json --out datasets/casual/development.labels.json
uv run chessbench label --suite datasets/casual/test.json --out datasets/casual/test.labels.json

uv run chessbench probe examples/v1/four_candidates.json --suite datasets/casual/development.json --labels datasets/casual/development.labels.json --effort-budget 3000 --out runs/v1/probe.json
uv run chessbench sensitivity examples/v1/four_candidates.json --suite datasets/casual/development.json --labels datasets/casual/development.labels.json --budgets 500 1500 3000 --out runs/v1/sensitivity.json
```

Splits group by the entire source game. Position samples are uniform within games, have complete move histories, and carry multiple tags without duplicated scoring rows. Exact board overlap between splits is rejected. Small PGN inputs can yield an empty hash-assigned split; provide more independent games rather than splitting adjacent positions from one game.

Labels evaluate all legal moves from the same root with fixed node budgets, then repeat with a larger node budget. They retain raw centipawns, mate categories, engine WDL when available, the initial pass, and instability flags. Differences are computed before reporting caps. Random accuracy is the exact average across legal moves, not one lucky random choice. Labels include the binary hash, engine identity/options, suite hash, search budgets, and a content checksum. Engine WDL describes engine self-play, not a casual player's chance of winning.

`suite challenge` derives a separate fifth-best-move-gap challenge set. It needs its own matching labels if evaluated as a standalone suite. Representative and challenge results should be reported separately. `suite migrate suite.json --out datasets/legacy.json` preserves legacy positions for exploration; it marks game provenance and earlier history as unavailable and does not create false independent-game confidence intervals.

## Model comparisons

```sh
uv run chessbench generate --model PROVIDER/MODEL --out runs/v1/author/session.json

# Local default: one trial, three requests per model, 16,384 tokens per request.
uv run chessbench --config examples/v1-smoke.toml compare --models PROVIDER/MODEL_A PROVIDER/MODEL_B --runs-dir runs/v1/live

# Publication report: defaults to five independent trials per model.
uv run chessbench compare --publication --models PROVIDER/MODEL_A PROVIDER/MODEL_B --dev-suite datasets/casual/development.json --dev-labels datasets/casual/development.labels.json --suite datasets/casual/test.json --labels datasets/casual/test.labels.json --runs-dir runs/v1/publication
```

The default `development` mode uses a draft followed by two revisions. Feedback includes public position performance, concrete errors and traces, rule activation, four paired-color random/greedy games, four queen/rook conversion games, and exact mate-in-one checks. Games use fixed public seeds, the configured per-move and optional game caps, and at most 160 plies (or the lower configured horizon). Public tasks are in the initial prompt. Full position/game diagnostics are saved per round. `--no-dev-games` is an explicit position-only ablation; mechanical execution checks remain.

Three rounds are a fixed request budget, not three guaranteed valid drafts. A provider refusal ends the session without repair prompts. Otherwise all rounds run even if the first draft is valid. `--cycles` and `--max-tokens` override the defaults; the requested allowances are frozen. Three default requests permit 49,152 requested completion tokens, shared between reasoning and visible JSON. Excess provider-reported usage is flagged, never silently normalized.

Reasoning defaults to `--reasoning-effort low`. Providers must support all supplied parameters (`require_parameters=true`); unsupported configurations fail rather than silently dropping controls. `--reasoning-max-tokens 4096` is an alternative for providers supporting token-budget reasoning and leaves at least 4,096 of the total allowance for JSON. Effort levels are provider-dependent, so low effort is not a guaranteed numeric reservation. Requested controls, returned provider/model identity, reported reasoning/completion tokens, cost, and accounting anomalies are retained. Missing usage stays unknown. [OpenRouter reasoning controls](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens), [parameter support routing](https://openrouter.ai/docs/guides/routing/provider-selection#requiring-providers-to-support-all-parameters).

`--mode single` selects one request, without requiring `--cycles 1`. `--mode recursive` defaults to three rounds of schema/size and mechanical execution feedback, without measured development accuracy or games. These ablations ignore configured development files; explicitly passing development data to them is an error. The Python authoring API uses the same defaults, with development data supplied as objects.

Dataset paths can be declared once in the config file:

```toml
[authoring]
dev_suite = "datasets/casual/development.json"
dev_labels = "datasets/casual/development.labels.json"
test_suite = "datasets/casual/test.json"
test_labels = "datasets/casual/test.labels.json"
```

Config paths are relative to the TOML file; CLI paths are relative to the working directory and take precedence. `[authoring]` is separate from model-visible `[v1]` game settings. The repository and smoke configs supply synthetic development and test pairs. Test positions are never passed into authoring. Missing, mismatched, or overlapping inputs fail before requests, including test overlap with public execution fixtures.

`--publication` defaults to five independent trials and rejects explicit counts below five. It requires both development and test suites labelled as human-game data, matching frozen labels, and no overlapping source games or boards. This is a minimum reporting protocol, not proof of representative sampling, adequate power, or human usability. It writes local artifacts and sends no publication or message anywhere. Default local comparisons are marked as previews even when every model returns a valid policy.

The model receives no shell, filesystem, network tool, arbitrary code execution, or sealed test artifact. The trusted host performs the public evaluation. Final test data is used only after authoring; supplying a test suite as development feedback is rejected.

Candidate selection is declared before authoring: among executable candidates, minimize public-game procedure forfeits, then maximize wins, conservative game score, and position accuracy, then minimize position budget stops and guide words. These are lexicographic criteria; exact ties retain the earlier draft. With game feedback disabled the game criteria are zero. Runtime-invalid drafts cannot become the incumbent. Single/recursive ablations retain the last executable draft. Final game/test outcomes never select a candidate.

Scores include invalid and truncated submissions as zero. Provider refusals have no chess score; comparisons with refusals or infrastructure errors remain partial and unrankable. Reported token-cap violations or missing completion accounting also prevent publication eligibility. Detailed attempt outcomes distinguish truncation, parsing, validation, and runtime failures. Matched leaderboard rows use the comparison's trial accounting; guide size and work describe completed policies. Degenerate bootstrap intervals are suppressed. More games from one constitution do not replace independent authoring trials.

Resume requires matching immutable manifests, including a comparison-level protocol manifest. Games, reports, comparisons, sessions, and labels are checksummed. Source is checked before and after requests and games; drift aborts the run and preserves checkpoints, including a paid response received during an edit. Restart in a new process/directory after changes. There is no destructive `--force` path. Compatible groups separate source versions, game settings, reasoning controls, selection rules, and feedback data. V1.2 changes move-fact semantics and defaults; use a new directory rather than resuming v1_1.

Move facts (`captured`, `capture`, `castles`, source, destination, promotion) retain their discovery position inside `after`. Board queries such as `piece_at` use the current imagined board. `after` itself requires the discovery position, preventing reuse of an already-played root move. Guides bracket conditional operands and include the actual work/memory limits, tariff, and stopping rules; this text counts toward the word cap. The cumulative game cap is optional and disabled by default. Work remains measured on every turn and summed per game.

## Human pilot

Replace the IDs and strata in `examples/study/participants.template.json` with a registry of eligible, pseudonymous participants. The file is a template, not evidence of enrolled people. Obtain baseline ability before randomization. Prepare a dedicated study suite rather than distributing the sealed model test set.

```sh
uv run chessbench --config examples/v1-smoke.toml study prepare examples/v1/four_candidates.json --suite datasets/study/development.json --labels datasets/study/development.labels.json --participants participants.json --out studies/pilot --mode execution

uv run chessbench study analyse studies/pilot --responses responses/pilot01.json responses/pilot02.json --out studies/pilot/results.json
uv run chessbench study calibrate studies/pilot/results.json --out studies/pilot/timing-fit.json
uv run chessbench study plan studies/pilot/results.json --effect 0.10 --out studies/pilot/sample-size-plan.json
uv run chessbench leaderboard --runs-dir runs/v1 --study-reports studies/pilot/results.json
```

Participants are randomized in shuffled blocks within ability strata to constitution, conventional advice, or unaided play. Each receives a guide, printable boards/worksheets, and a response template. The facilitator keeps assignments and answer keys in `private/`. Templates contain no observations and analysis rejects unfilled move/time placeholders. Record stopwatch time, lookups, abandonment, rule choice, concept answers, actual procedure errors, accounting difficulties, and facilitator-verified execution. The facilitator tracks experimental work/memory allowances during execution pilots; this does not demonstrate independent human accounting. Record game colors, time controls, and procedure verification to audit balance and adherence. Later retention is separate. `--mode advice` measures use with personal judgment. [Prepared candidates and pilot instructions](../../examples/pilot/README.md) provide a starting point.

The analysis reports missing responses, accuracy if labels exist, move/rule/concept agreement, decision time, retention, and game results by arm. Unfinished games remain separate, with conservative sensitivity results. Position confidence intervals resample both participants and source games; game intervals resample participants and opening IDs. Small samples may not support an interval. Control differences are descriptive until allocation, baseline/opponent balance, missingness, and adequate power have been assessed.

Timing calibration requires at least eight human participants and twenty facilitator-verified correct executions. It fits nonnegative coefficients and holds out entire participants, reports prediction error, and never silently promotes the result to a universal tariff. Sample-size planning uses observed participant-level game-score variance with two planned control contrasts and a declared target improvement. These are pilot estimates, not guarantees. Synthetic responses cannot establish human usability or fit human timing costs.

## Additional opponents and legacy isolation

`examples/maia.toml` provides a generic UCI adapter configuration for Maia via lc0. Supply lc0, a weight file, and a supported backend; update both the engine argument and `model_files` so weights are fingerprinted. [The Maia authors specify one-node play to disable search](https://github.com/CSSLab/maia-chess#how-to-run-maia). No model weights are downloaded implicitly. Nominal rating labels are descriptive and never converted into a claim about a human Elo scale.

V0 is archived under `archives/v0-2026-09-09.*`; its historical instructions are in `docs/v0-README.md`. Read-only legacy commands remain available via `--legacy`. The shell-agent author/compiler is retired from the CLI. Existing generated bots can be compared experimentally inside a resource-limited, network-disabled Docker container:

```sh
docker build -f docker/legacy.Dockerfile -t chessbench-legacy .
docker image inspect chessbench-legacy --format '{{.Id}}'
# Substitute that immutable sha256 image ID:
uv run chessbench --legacy --legacy-image sha256:IMAGE_ID evaluate examples/reference_bot
```

Only bot.py, its constitution, the protocol host, and read-only runtime source are mounted. API credentials and evaluation data are not passed into the container. Containers are explicitly removed on timeout/restart. Docker is optional and not involved in v1. Legacy Python APIs are retained for trusted regression fixtures; do not call them directly on untrusted generated code outside the contained CLI path.

Actual human recruitment, human games, large representative datasets, and live model comparisons require people, selected data, and configured provider access. The repository supplies the executable workflows and records missing observations as missing.
