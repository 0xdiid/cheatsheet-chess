# chessbench

Can an AI write chess rules that an ordinary player can learn, follow, and win with?

**V1.5 turns a model ID into one constitution-quality score out of 100.** The model writes a reusable procedure. A deterministic interpreter plays its moves and produces the same rules as a human playing card. Shared chess concepts, ordered priorities, and bounded calculation replace generated code and arbitrary weighted formulas.

```sh
uv sync
# Set OPENROUTER_API_KEY in your environment for model authoring.
uv run chessbench evaluate openai/gpt-6-astra
uv run chessbench compare openai/gpt-6-astra anthropic/claude-opus-5 x-ai/grok-4.6
```

No configuration file, engine installation, dataset preparation, or opponent selection is required. Unique short IDs also work, for example `evaluate gpt-6-astra`. Output is pretty by default; add `--json` for scripts. Results and illustrated guides are saved under `runs/v1_5/`. Run the same command to resume; add `--fresh` to author again.

Try the entire evaluation locally, without an API key:

```sh
uv run chessbench evaluate baseline:reference
uv run chessbench compare baseline:first-legal baseline:principles baseline:reference
```

The defaults are deliberately fixed:

| Choice | Default |
| --- | --- |
| Authoring | Eight iterative rounds, each draft scored on 76 public development games; retain the best feasible draft |
| Format repair | One separate repair per round |
| Tokens | 16,384 per draft; 8,192 per repair |
| Reasoning | Advertised low effort, or 2,048 tokens when supported |
| Independent trials | One by default; use `--trials 3` or more to compare models, because single trials vary by several points |
| Evaluation | 128 paired-colour arena games (32 against each of four opponents), 24 conversions, 32 tactical checks |
| Human procedure | Shared vocabulary, ordered priorities, selective calculation up to seven plies |
| Output | Pretty table, a score out of 100, component scores, reference control and saved guides |

The score combines **70% arena performance, 20% endgame conversion, and 10% tactical accuracy**, multiplied by procedure completion and a playing-card length factor. The bundled reference scores **75.7**, simple shared principles **54.6**, and first-legal play **8.5**. These are comparison anchors, not human ratings. A submission that duplicates a published procedure gets no score.

V1.5 keeps the v1.3 rule format and changes the measurement: the authoring prompt no longer contains a playable example, the saturated random opponent is replaced by the shared-principles procedure, there are four times as many arena games and three times as many conversions, authoring has eight rounds instead of three, and every model is asked for plain JSON instead of provider-specific strict schemas. V1.3 scores are not comparable; that protocol is the `v1.3` git tag and its runs stay under `runs/v1_3/`.

**This is an automated proxy for the goal.** It does not establish that a typical person can execute the rules or win more games. Recognition work, arithmetic, depth, guide size, unfinished games, and task failures remain visible in the saved report. Actual learning and game benefit have a separate observed-data workflow:

```sh
uv run chessbench build baseline:reference --out runs/v1_5/guide
uv run chessbench trace baseline:reference
uv run chessbench vocabulary fork
uv run chessbench study prepare baseline:reference --out runs/v1_5/study
uv run chessbench study analyse runs/v1_5/study path/to/observations.json
```

The study distinguishes first use, transfer after an hour of practice, and retention after at least seven days, with shared-principles and unaided controls. Synthetic data never count as human validation.

Read [the v1.3 protocol and commands](docs/v1_3.md) (the rule format is unchanged), [v1.3 release validation](docs/v1_3-validation.md), and [the reference playing card](examples/v1_3/reference/guide.md).

For provider diagnostics, `uv run chessbench doctor MODEL…` checks current public capabilities without a paid request. Authoring pins a compatible endpoint, omits unsupported optional controls, preserves raw error bodies, and never automatically repeats a request with uncertain delivery or billing.

Earlier work remains available through `chessbench --v1.2 …`; its configuration, results, and [documentation](docs/v1/usage.md) belong to that older protocol. The v1.1 and v1.2 runs are preserved. Pre-redesign inspection commands use `--legacy`.

For development:

```sh
uv run pytest -q
# Full default local games, simulated-provider authoring, recovery, replay and study checks. About 20 minutes.
uv run python scripts/check_protocol.py
```

The simulated provider validates the workflow, not model quality. The primary implementation is in `src/chessbench/v13/`; earlier interpreters remain for compatibility and regression coverage.
