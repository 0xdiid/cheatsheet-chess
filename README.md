# chessbench

Can an AI write chess rules that an ordinary player can learn, follow, and win with?

**V1.3 turns a model ID into one constitution-quality score out of 100.** The model writes a reusable procedure. A deterministic interpreter plays its moves and produces the same rules as a human playing card. Shared chess concepts, ordered priorities, and bounded calculation replace generated code and arbitrary weighted formulas.

```sh
uv sync
# Set OPENROUTER_API_KEY in your environment for model authoring.
uv run chessbench evaluate openai/gpt-6-astra
uv run chessbench compare openai/gpt-6-astra anthropic/claude-opus-5 x-ai/grok-4.6
```

No configuration file, engine installation, dataset preparation, or opponent selection is required. Unique short IDs also work, for example `evaluate gpt-6-astra`. Output is pretty by default; add `--json` for scripts. Results and illustrated guides are saved under `runs/v1_3/`. Run the same command to resume; add `--fresh` to author again.

Try the entire evaluation locally, without an API key:

```sh
uv run chessbench evaluate baseline:reference
uv run chessbench compare baseline:first-legal baseline:principles baseline:reference
```

The defaults are deliberately fixed:

| Choice | Default |
| --- | --- |
| Authoring | Three iterative rounds; retain the best feasible draft |
| Format repair | One separate repair per round |
| Tokens | 16,384 per draft; 8,192 per repair |
| Reasoning | Advertised low effort, or 2,048 tokens when supported |
| Independent trials | One; revisions are not independent trials |
| Evaluation | 32 paired-colour arena games, eight conversions, 32 tactical checks |
| Human procedure | Shared vocabulary, ordered priorities, selective calculation up to seven plies |
| Output | Pretty table, a score out of 100, component scores, reference control and saved guides |

The score combines **70% arena performance, 20% endgame conversion, and 10% tactical accuracy**, multiplied by procedure completion and a playing-card length factor. The bundled reference scored **79.9**, simple shared principles **72.8**, and first-legal play **6.1** in release validation. These are comparison anchors, not human ratings.

**This is an automated proxy for the goal.** It does not establish that a typical person can execute the rules or win more games. Recognition work, arithmetic, depth, guide size, unfinished games, and task failures remain visible in the saved report. Actual learning and game benefit have a separate observed-data workflow:

```sh
uv run chessbench build baseline:reference --out runs/v1_3/guide
uv run chessbench trace baseline:reference
uv run chessbench vocabulary fork
uv run chessbench study prepare baseline:reference --out runs/v1_3/study
uv run chessbench study analyse runs/v1_3/study path/to/observations.json
```

The study distinguishes first use, transfer after an hour of practice, and retention after at least seven days, with shared-principles and unaided controls. Synthetic data never count as human validation.

Read [the v1.3 protocol and commands](docs/v1_3.md), [release validation](docs/v1_3-validation.md), and [the reference playing card](examples/v1_3/reference/guide.md).

For provider diagnostics, `uv run chessbench doctor MODEL…` checks current public capabilities without a paid request. Authoring pins a compatible endpoint, omits unsupported optional controls, preserves raw error bodies, and never automatically repeats a request with uncertain delivery or billing.

Earlier work remains available through `chessbench --v1.2 …`; its configuration, results, and [documentation](docs/v1/usage.md) belong to that older protocol. The v1.1 and v1.2 runs are preserved. Pre-redesign inspection commands use `--legacy`.

For development:

```sh
uv run pytest -q
# Full default local games, simulated-provider authoring, recovery, replay and study checks.
uv run python scripts/check_v1_3.py
```

The simulated provider validates the workflow, not model quality. The primary implementation is in `src/chessbench/v13/`; earlier interpreters remain for compatibility and regression coverage.
