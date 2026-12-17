# chessbench

How much chess can a model put into a written procedure?

**V1.6 turns a model ID into a score out of 100.** The model does not play chess and does not write code. It writes a constitution: ordered rules over a shared vocabulary of chess concepts, with bounded calculation. A fixed, deterministic interpreter then plays that procedure, exactly as written, against a ladder of opponents. The limits (a playing card of at most 1,200 words, calculation up to seven plies) are modelled on what a casual player could follow, but the score is about playing strength under those limits, not about people.

```sh
uv sync
# Set OPENROUTER_API_KEY in your environment for model authoring.
uv run chessbench evaluate openai/gpt-6-astra
uv run chessbench compare openai/gpt-6-astra anthropic/claude-opus-5 x-ai/grok-4.6
```

No configuration file, engine installation, dataset preparation, or opponent selection is required. Unique short IDs also work, for example `evaluate gpt-6-astra`. Output is pretty by default; add `--json` for scripts. Results and illustrated guides are saved under `runs/v1_6/`. Run the same command to resume; add `--fresh` to author again.

Try the entire evaluation locally, without an API key:

```sh
uv run chessbench evaluate baseline:reference
uv run chessbench compare baseline:first-legal baseline:principles baseline:reference
```

The defaults are deliberately fixed:

| Choice | Default |
| --- | --- |
| Authoring | Eight iterative rounds, each draft scored on 76 public development games; the model sees how every earlier draft scored; retain the best feasible draft |
| Format repair | One separate repair per round |
| Tokens | 16,384 per draft; 8,192 per repair |
| Reasoning | Advertised low effort, or 2,048 tokens when supported |
| Independent trials | Three per model; the score is their mean and the spread is reported. A failed trial is shown, not allowed to erase the others |
| Evaluation | 128 paired-colour arena games (32 against each of four opponents), 24 conversions, 32 tactical checks |
| Procedure limits | Shared vocabulary, ordered priorities, selective calculation up to seven plies |
| Output | Pretty table, a score out of 100, component scores, reference control and saved guides |

The score combines **70% arena performance, 20% endgame conversion, and 10% tactical accuracy**, multiplied by procedure completion and a playing-card length factor. The bundled reference scores **75.7**, simple shared principles **54.6**, and first-legal play **8.5**. These are comparison anchors, not human ratings. A submission that duplicates a published procedure gets no score.

V1.6 keeps the v1.3 rule format and changes the measurement: the authoring prompt no longer contains a playable example, the saturated random opponent is replaced by the shared-principles procedure, there are four times as many arena games and three times as many conversions, authoring has eight rounds instead of three, and every model is asked for plain JSON instead of provider-specific strict schemas. V1.3 scores are not comparable; that protocol is the `v1.3` git tag and its runs stay under `runs/v1_3/`.

Under v1.5, with three trials each, claude-opus-5.5 averaged 69.4, deepseek-v4.1-flash 60.3, kimi-k3.1-pro 49.3 and gpt-6-luna 42.9. V1.6 scores are not comparable with those.

The score says nothing about whether a person could execute a constitution. Tools for that separate question remain (`chessbench build`, `trace`, `vocabulary`, `study prepare`, `study analyse`), but no human observations have been collected and none feed the score.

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
