# Cheat Sheet

How much chess can a model put into a written procedure?

Using notes at the board is against the rules of chess. This benchmark asks a model to write the notes: a one-page cheat sheet that a fixed, limited player follows move by move. Results, every sheet and every tournament game are on the [results site](https://0xdiid.github.io/cheatsheet-chess/).

**V1.6 turns a model ID into a score out of 100.** The model does not play chess and does not write code. It writes a constitution: ordered rules over a shared vocabulary of chess concepts, with bounded calculation. A fixed, deterministic interpreter then plays that procedure, exactly as written, against a ladder of opponents. The limits (a playing card of at most 1,200 words, calculation up to seven plies) are modelled on what a casual player could follow, but the score is about playing strength under those limits, not about people.

```sh
uv sync
# Set OPENROUTER_API_KEY in your environment for model authoring.
uv run cheatsheet evaluate openai/gpt-6-astra
uv run cheatsheet compare openai/gpt-6-astra anthropic/claude-opus-5 x-ai/grok-4.6
```

No configuration file, engine installation, dataset preparation, or opponent selection is required. Unique short IDs also work, for example `evaluate gpt-6-astra`. Output is pretty by default; add `--json` for scripts. Results and illustrated guides are saved under `runs/v1_6/`. Run the same command to resume; add `--fresh` to author again.

Try the entire evaluation locally, without an API key:

```sh
uv run cheatsheet evaluate baseline:reference
uv run cheatsheet compare baseline:first-legal baseline:principles baseline:reference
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

The v1.6 run of 21 models (three trials each, December 2026) ranged from 25.5 to 79.5. The top five, claude-opus-5.6 79.5, gemini-4-argon 78.1, gemini-4-neon 76.8, gpt-6.3-astra 75.7 and claude-fable-5.2 74.0, are within the spread between their own trials, so the benchmark places them in one tier. claude-opus-5.6 ran after the standard settings began to state four limits explicitly, so under a different protocol id with the same limits. Scores from earlier protocol versions are not comparable.

A shallow tier, `uv run cheatsheet compare MODEL --shallow`, limits the sheet to 300 words and forbids calculation. It uses the same opponents and games, is scored separately, and is anchored on the hand-written principles sheet (54.6). All 21 models have run it (seven of them after the tier settings gained two fields, so under a different protocol id with the same limits): without calculation the best score is 68.2 and the standard tier's top three fall from 77 to 80 to about 65.5, while several weaker models score higher than they do with it.

A deep tier, `uv run cheatsheet compare MODEL --deep`, allows a 2,000-word sheet (no penalty through 1,600) whose calculations may keep 8 moves per turn and visit 4,096 positions, against 4 and 256. All 21 models have run it, and it is scored separately against the same reference sheet (75.5). Nineteen scored higher than in the standard tier, by 10 points on average at the same cost. The order changes: claude-opus-5.5 88.2, gpt-6.3-astra 87.3, gpt-6.2-sol 85.6, qwen4-max 84.9 and claude-opus-5.6 84.3 lead, and gemini-4-argon (78.9) is tenth. Nearly every sheet spent the wider search and none used the extra words; the longest is 1,426.

The games average is the plain mean of a model's three tier scores: claude-opus-5.6 76.5, gpt-6.3-astra 76.2, gemini-4-neon 74.6, claude-fable-5.2 74.4, gemini-4-argon 74.2. Weighting, ranking or rescaling the tiers gives nearly the same order. Against the Artificial Analysis Intelligence Index (`scripts/external.json`, which has no figure for claude-opus-5.6 yet, so the correlations cover the other 20 models), the mean has a rank correlation of 0.87, higher than standard (0.70), shallow (0.77) or deep (0.82) alone.

Every published sheet is also graded on 701 fixed positions (`scripts/position_test.py`, results in `scripts/positions.json`): 390 positions from saved games, where a move counts as right within 2% win probability of Stockfish's best; 111 forced mates in 1 to 4; and 200 king and rook endings with exact mate distances. The mates and endings come from [matetrack](https://github.com/vondele/matetrack), which is GPL and downloaded when the script runs. The position score agrees with game results (rank correlation 0.93) and is much cheaper to compute. The site's Overall score is three parts games average to one part position score: gpt-6.3-astra 68.8, claude-opus-5.6 68.7, gemini-4-neon 66.9, gemini-4-argon 66.7, claude-fable-5.2 66.1. Its rank correlation with the Intelligence Index is 0.86, so the blend adds detail, not accuracy.

## The Cheat Sheet Open

A separate round-robin plays the models' sheets against each other. Every sheet meets every other model's sheets over four openings with both colours. A win is 3 points and a draw is 1; a level match goes to the side with more wins, then to the side with more material left in its drawn games. The tournament depends on who entered, so it is a showcase and does not feed the benchmark score.

```sh
uv run python scripts/tournament.py runs/v1_6 OUT_DIR
uv run python scripts/build_site.py runs/v1_6/comparisons/ID/comparison.json OUT_DIR docs
```

The code calls a cheat sheet a constitution; they are the same thing.

The score says nothing about whether a person could execute a constitution. Tools for that separate question remain (`cheatsheet build`, `trace`, `vocabulary`, `study prepare`, `study analyse`), but no human observations have been collected and none feed the score.

Read [the v1.3 protocol and commands](docs/v1_3.md) (the rule format is unchanged) and [the reference playing card](examples/v1_3/reference/guide.md).

For provider diagnostics, `uv run cheatsheet doctor MODEL…` checks current public capabilities without a paid request. Authoring pins a compatible endpoint, omits unsupported optional controls, preserves raw error bodies, and never automatically repeats a request with uncertain delivery or billing.

For development:

```sh
uv run pytest -q
# Full default local games, simulated-provider authoring, recovery, replay and study checks. About 20 minutes.
uv run python scripts/check_protocol.py
```

The simulated provider validates the workflow, not model quality. The implementation is in `src/chessbench/v13/`. Earlier protocols and their experiments are in the git history under the tags `v1.3` to `v1.6`.
