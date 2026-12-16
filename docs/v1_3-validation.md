# V1.3 release validation

Validated on September 10, 2026. Final artifacts are under `runs/v1_3-validation/final/`. This validates the implementation and local controls; it does not report results for live model authoring or human participants.

## Default benchmark

The full published protocol ran against three controls with identical settings: 32 arena games, eight conversions, and 32 tactical checks per constitution.

| Constitution | Score /100 | Arena W–D–L–unfinished | Conversion wins | Tactical tasks | Primary completion | Playing-card words |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| First legal move | 6.052 | 0–5–20–7 | 0/8 | 2/32 | 100% | 156 |
| Shared principles | 72.760 | 20–1–11–0 | 8/8 | 27/32 | 100% | 296 |
| Classical reference | 79.896 | 18–10–4–0 | 8/8 | 31/32 | 100% | 583 |

Tactics in the headline are a macroaverage across categories, so 31/32 tasks corresponds to a 95.83% tactical component. Unfinished arena games score zero, and their possible-result bounds remain in the report. These figures are protocol-specific anchors, not Elo ratings or win probabilities against people.

The reference uses seven rules, one calculation, and 24 shared concepts. Its learning guide is 819 words in addition to the 583-word playing card. Its ordinary search depth is three plies with selective extensions to five. Among 854 evaluated decisions, there were 716 calculations and no incomplete primary calculations or fallback moves. The 131 work-budget stops occurred after a completed ordinary comparison; the optional deeper pass could stop without losing that result.

The reference's 95th-percentile decision used 59,998 work units, 799 imagined recognition/search positions, and 2,185 metered arithmetic operations. This is substantial work. The vocabulary and retained material counts remove arbitrary repeated formulas, but these results do not demonstrate that people can carry out the full reference procedure in a classical game. The human learning study is the next empirical test of that assumption.

The simple principles control scored well against the limited pool and converted all constructed endings. That is useful evidence that the benchmark recognizes basic competence, and a reminder that a score near 80 is not broad chess mastery. The pool and fixtures remain fixed and constructed; they should eventually be checked against representative human positions and observed assisted games.

## Authoring lifecycle and recovery

`scripts/check_v1_3.py` used an explicitly simulated HTTP provider to exercise the entire default workflow:

1. A malformed draft consumed the first normal request.
2. A separate 8,192-token format-repair request produced the principles constitution.
3. The second ordinary round produced the reference constitution, which improved the public development score and became incumbent.
4. The third ordinary round produced first-legal play. The earlier, better incumbent survived.
5. The selected constitution completed the final default evaluation.
6. Repeating the trial reused the saved session and evaluation without another completion request.

There were four simulated completion requests, three valid drafts, and two chess revisions. No real model or paid request was used. The protocol permits at most six requests and 73,728 requested completion tokens when every round needs repair.

The release script independently replayed all **184 games** from the three final baseline evaluations, three development evaluations, and selected final evaluation. Every recorded move was legal; final boards matched; work and imagination counts stayed within limits. All seven reports were checksum verified. A generated 18-participant learning-study package with an empty template correctly reported human validation as `not_measured`.

## Provider preflight

The final routing implementation successfully checked live public model and endpoint catalogs for all nine model IDs from v1.2:

| Model | Selected endpoint |
| --- | --- |
| `anthropic/claude-fable-5` | `anthropic` |
| `anthropic/claude-fable-5.1` | `anthropic` |
| `anthropic/claude-opus-5` | `anthropic` |
| `google/gemini-3.7-flash` | `google-ai-studio` |
| `moonshotai/kimi-k3` | `moonshotai/mxfp4` |
| `openai/gpt-5.6-sol` | `openai` |
| `openai/gpt-6-astra` | `openai` |
| `x-ai/grok-4.6` | `xai` |
| `z-ai/glm-5.3-flash` | `modal/fp8` |

All nine advertised schema output and low reasoning effort at the selected endpoint. Unsupported temperature and seed controls were omitted. Ordinary capacity was preferred over discounted flex service. The snapshots and exact plans are sealed in `provider-preflight.json`; catalog availability can change after this check.

The environment did not have `OPENROUTER_API_KEY`, so **paid completion acceptance, actual token enforcement, cost, and live model quality remain unverified**. Capability preflight is not a substitute for a completed paid request. Model-generated constitutions still need a new v1.3 trial run.

## Automated checks and compatibility

**219 tests passed**, including all prior protocol regression tests and the new v1.3 coverage. The new coverage checks schema/context errors, cyclic definitions, unsafe forks, en passant, outpost recognition after pawn movement, legal evasions, exhaustive root discovery, incremental material, opponent minimization, interrupted deepening, deterministic guides, score components, fixture splits, checkpoints, repair budgets, incumbent selection, refusal/error/accounting distinctions, exact model aliases, provider routing, and human-study observation handling.

`uv run --frozen chessbench --version` returned protocol 1.3. The installed command validated a constitution from outside the repository. Pretty leaderboard output and the `--v1.2` compatibility route worked. `uv lock --check --offline` passed, as did `git diff --check`.

All **113 input-file hashes** recorded by the v1.2 postmortem still match. The sealed v1.1 and v1.2 comparison checksums are unchanged. Their scores remain historical results under their original protocols.

Final protocol identity: `33e0d019112b527a`. The default comparison is at `runs/v1_3-validation/final/default/comparisons/b8b6c65270ebf50b/comparison.json`. The validation manifest is `runs/v1_3-validation/final/validation.json`, with hashes of every evaluated report. Future source, dependency, platform, or protocol changes produce a different identity.

To repeat validation on the same implementation:

```sh
uv run pytest -q
uv run python scripts/check_v1_3.py --out runs/v1_3-validation/final
```

Use a new output root after changing the implementation. The script deliberately refuses to combine incompatible study or experiment manifests.
