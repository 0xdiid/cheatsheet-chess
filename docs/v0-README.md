> Archived v0 description. These claims and commands are historical; use the current README for v1.

# chessbench

A benchmark that measures how well an LLM can author a **chess-playing
constitution**: a glossary plus an ordered, nested list of rules that fully
determines how a chess bot plays. The model never plays chess directly; it
writes law, and a sandboxed pipeline executes that law literally.

The target is the simplest set of rules a **person** could follow at the board
in a classical game and still play as well as possible. So every bot is metered
and capped at a fixed budget of by-hand work per move (default 300 steps, see
**Effort budget** below). Without that cap the benchmark rewards specifying a
conventional search engine, and the winner is decided by who granted themselves
the most compute -- not by who understands chess.

## How it works

```
 LLM under test                     sandboxed scoring (never fed back to the LLM)
┌──────────────┐    session.json   ┌──────────────┐   bot.py    ┌──────────────┐
│   harness     │ ───────────────▶ │ builder agent │ ─────────▶ │   referee     │
│ single/tools/ │   constitution   │ (opencode +   │  build_    │ bot vs ladder │
│  recursive    │                  │  openrouter)  │  report    │ rating+score  │
└──────────────┘                   └──────────────┘             └──────────────┘
```

1. **Harness**: the tested LLM gets the bench prompt and produces a constitution
   (JSON: `definitions` + nested `rules`). The prompt states the full scoring
   economics up front (rendered from the live config): the opponent ladder, the
   fallback weights, the composite formula, the word budget, the effort budget
   with its full price list, and the per-move time budget. The benchmark measures optimization under known economics, not
   whether the model guesses them. Three formats:
   - `single`: one completion, no tools (OpenRouter chat API).
   - `tools`: one agent session with shell/file tools (opencode), final answer
     written to `constitution.json`.
   - `recursive`: N refinement cycles; each cycle the model reviews and rewrites
     its previous constitution, alongside static self-info (length metrics,
     word-budget status, advisory jargon lint). No evaluation feedback ever
     reaches it.
   - `recursive-tools`: the two combined. N agent sessions share one persistent
     scratch workspace, so notes and scratch scripts carry over between cycles;
     each refinement cycle starts from `constitution.json` plus the same static
     self-info. The model can script its own checks (a `.venv` that imports
     python-chess is provisioned), but Stockfish is shimmed off the PATH so it
     cannot rebuild the evaluation ladder locally. No evaluation feedback ever
     reaches it.
2. **Builder**: our own coding agent (opencode + OpenRouter by default,
   configurable) compiles the constitution into `bot.py`. It is forbidden from
   using chess judgment: rules are read literally, and any rule using a
   non-standard term that is not in the glossary is ignored and logged in
   `build_report.json`.
3. **Word budget**: before building, a constitution over the configured budget
   (default 1000 words) is trimmed: trailing top-level rules first (rule order
   is priority, so the cheapest cut is from the back), then trailing
   definitions. Drops are logged in the report
   (`rules_dropped_over_budget` / `definitions_dropped_over_budget`), and
   length metrics score the trimmed constitution, i.e. what actually plays.
4. **Referee**: the bot runs in an isolated subprocess and plays the opponent
   ladder (random mover, greedy capturer, Stockfish at several UCI_Elo levels).
   Moves come only from the ruleset. If no rule applies, or the bot returns an
   illegal move, crashes, or times out, the referee plays a uniformly random
   legal move and counts why.
5. **Scoring** produces three headline numbers plus length metrics, all
   computed in `src/chessbench/scoring/score.py`:
   - **rating**: maximum-likelihood performance Elo over all games (draws = 0.5),
     anchored by the opponents' nominal ratings. Internally consistent
     "chessbench Elo", not FIDE.
   - **quality score**: 100 minus deductions:
     - fallback rates weighted by cause: no_rule 40, illegal 60, timeout 80,
       error 80 (weight × share of bot moves)
     - ignored rules: 20 × (ignored / total rules in the build report)
     - flat 50 if no valid constitution was produced at all
   - **composite score**: separates smart from merely comprehensive. With
     `skill = max(0, rating - 400)` (the premium over the random-mover
     baseline, i.e. over an empty constitution):
     - `efficiency = skill / (words / 100)`: rating points earned per 100
       words of constitution text
     - `composite = skill × (quality / 100) / log2(2 + words / 100)`: playing
       strength, cleanly executed, discounted by verbosity. A 1000-word
       constitution needs about 2.3× the skill of a 100-word one to tie, so
       padding with marginal rules costs more than it earns.
   - **length metrics**: definitions, top-level rules, condition clauses,
     total rule nodes, words, characters.

## Effort budget

Each move, a bot may spend `effort_budget` steps of by-hand work. A step is one
deliberate act at the board, priced in `src/chessbench/scoring/effort.py`:

| act | steps |
| --- | --- |
| look at a square, or read one piece off the board | 1 |
| find and verify one legal move | 2 |
| see who attacks a square | 6 |
| play a candidate move out on the board | 10 |
| take it back | 2 |
| see that a position is *not* mate or stalemate | 8 |
| prove that it *is* (no legal move exists) | 36 |
| check the record for a repetition or the 50-move count | 15 |

Two rules keep the number honest. Charges are **per unit of information, not
per call**: reading the board with one `piece_map()` costs 32, the same as 32
`piece_at()` calls, so the builder's coding style cannot buy a discount. And
only the **bot's own acts** are billed: python-chess calls itself constantly
(`is_checkmate()` generates moves, `is_repetition()` replays the stack) and
that bookkeeping is not the reader's work.

Spending the budget stops the clock the bot sees: `time.monotonic()` jumps past
any plausible deadline, so a constitution that defines its own time limit takes
the abort path it already has and plays its best move so far. Nothing is
raised, so a well-formed bot degrades exactly as it would on a real timeout. A
bot that never consults a clock is stopped anyway, at 1.5x the budget, and
forfeits the move as a timeout.

For scale, one move costs the top constitutions on the current leaderboard
between 5 and 10 million steps -- two to four months of hand calculation each.
`examples/human_budget_bot/` is a 144-word reference constitution written for
the budget instead of retrofitted to it.

## Constitution format

See `src/chessbench/prompts/constitution_format.md` (embedded in every prompt).
Short version: a glossary of `{term, definition}` pairs and an ordered list of
rules, where each rule is `{statement, conditions: [rule...]}`. Rules are
evaluated top to bottom; first applicable rule wins; conditions qualify their
parent ("unless facing the Sicilian"). Only formal rules-of-chess vocabulary
(see `standard_vocab.md`) may be used undefined; everything else, from
"material" to "Scotch Gambit", must have a mechanically checkable definition or
the rule is discarded.

## Setup

```
brew install stockfish        # opponents
uv sync                       # python deps
export OPENROUTER_API_KEY=... # harness + (via opencode) builder
# install opencode (https://opencode.ai) for the builder agent and tools mode
```

## Usage

```bash
# 1. run a session against a model (any OpenRouter model id)
uv run chessbench generate --mode single --model anthropic/claude-sonnet-4.5 --out session.json
uv run chessbench generate --mode recursive --cycles 3 --out session.json
uv run chessbench generate --mode recursive-tools --cycles 3 --out session.json

# 2. fast feedback on a constitution (schema + jargon lint)
uv run chessbench validate session.json

# 3. full sandboxed scoring: build the bot, play the ladder, report
uv run chessbench score session.json --workdir runs/sonnet-single

# a single rung at a chosen budget (overrides the config, records it on the report)
uv run chessbench evaluate runs/x/bot --effort-budget 300

# repeat the pass and average it: one run is mostly noise
uv run chessbench score session.json -n 5 --workdir runs/sonnet-single

# or piecewise:
uv run chessbench build session.json --workspace runs/x/bot
uv run chessbench evaluate runs/x/bot

# benchmark several models in one shot (generate + score each, same seed)
uv run chessbench compare --models anthropic/claude-sonnet-4.5 openai/gpt-5.2 \
    --mode single --runs-dir runs

# 5 independent trials per model, averaged
uv run chessbench compare --models anthropic/claude-sonnet-4.5 openai/gpt-5.2 \
    --mode single -n 5 --runs-dir runs

# scores-by-model over time
uv run chessbench leaderboard --sort composite_score
```

### Repeated trials (`-n`)

A single run is dominated by noise: the model samples a different constitution
each time, the builder agent compiles it differently, and the ladder games are
themselves stochastic. Recursive mode does not fix this, it refines one sample.
`-n N` on `score` and `compare` runs the whole pass N times and reports the
mean, sample stdev, and range; `compare` re-generates a fresh session per trial,
so the spread covers model variance too.

Each trial lands in its own directory and gets its own game seed:

```
runs/<model>--<mode>/
  trial-01/   session.json, bot/, report.json   (seed 0)
  trial-02/   ...                               (seed 1)
  aggregate.json
```

Nothing is deleted by default. Completed trials are reused as-is, so re-running
with a larger `-n` only runs the new trials, and an interrupted batch resumes
where it stopped. `--force` wipes the run directory and starts over. A trial
that fails (bad API call, timeout) is recorded in `aggregate.json` and the rest
continue; if every trial fails, the model gets a FAILED leaderboard row.

Every `score` and `compare` run appends one row to `runs/leaderboard.json`
(model, mode, seed, builder model, trial count, mean headline scores with their
stdev, length metrics, and the run directory), so results accumulate across
sessions.

`chessbench score` and `evaluate` accept `--skip-missing-engines` to drop the
Stockfish rungs when the binary is absent (useful for dev).

No LLM needed to try the pipeline: `examples/reference_bot/` is a hand-compiled
build of `examples/sample_constitution.json`:

```bash
uv run chessbench evaluate examples/reference_bot
```

## Configuration

`chessbench.toml` in the working directory (or `--config path`). Covers the
opponent ladder (kinds: `random`, `greedy`, `stockfish` with `uci_elo` or
`skill_level`), games per opponent, move timeout, the word budget
(`word_budget`, 0 to disable), harness/builder models, and the builder/tools
agent commands (`{model}`/`{prompt}` placeholders). Ladder, timeouts, and
budget also feed the rendered bench prompt, so changing them changes what the
tested model is told.

## Layout

```
src/chessbench/
  schema.py           constitution + report models (pydantic, strict)
  validation.py       advisory jargon lint
  prompts/            bench prompts, builder prompt, shared format + vocab
  harness/runner.py   single / tools / recursive / recursive-tools session runners
  scoring/
    builder.py        workspace prep, builder agent invocation, smoke test
    bot_host.py       line-protocol shim run inside the bot subprocess
    referee.py        bot process management, opponents, game loop, fallbacks
    elo.py            MLE performance rating
    score.py          composite score + deduction weights
    aggregate.py      mean/stdev across repeated trials
  pipeline.py         one trial (build -> evaluate -> report) and the -n loop
  leaderboard.py      scores-by-model rows and table rendering
  cli.py
examples/             sample constitution + hand-written reference bot
tests/                no-network, no-stockfish test suite
```

## Design notes

- **Sandboxing**: the builder and referee never communicate with the tested LLM.
  The recursive modes feed back only the model's own previous constitution plus
  static self-info the model could compute itself (word count, jargon lint);
  never game results or build reports. In `recursive-tools` the model may test
  its constitution with its own scripts (that is still self-computed info), but
  the workspace shims Stockfish to keep it from reconstructing the ladder.
- **Determinism**: bots must never randomize; all randomness is the referee's
  counted fallback (plus seeded opponent randomness), so "random move" penalties
  are exact, and runs are reproducible via `--seed`.
- **Crash isolation**: bots run behind a subprocess line protocol with per-move
  timeouts; a hung or crashed bot costs fallbacks, never the run.
- **Weak anchors**: Stockfish's UCI_Elo floor is 1320, far above a typical
  constitution bot, so the ladder includes nominal anchors (random 400, greedy
  800) to keep ratings meaningful at the bottom of the scale.
