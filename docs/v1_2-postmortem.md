# v1_2 postmortem

**The best chess bot improved, and the benchmark is easier to audit. We still have no evidence that an average person can follow a constitution and improve their chances of winning.** Grok won six of twelve games, up from three. But only four of nine models completed authoring, none of the four beat the Stockfish opponent, and human usability remains unmeasured. This is progress toward a useful experiment, with several specific failures to address before another broad sweep.

The [original comparison](../runs/v1_2/comparison.json) is unchanged. The [audit record](../runs/v1_2-postmortem/analysis.json) and [reproduction script](../runs/v1_2-postmortem/analyse.py) are separate. This postmortem made no live model requests. It played eight additional local games with a rejected Gemini draft and tested five missed-mate positions with a modified Kimi scan limit; those are post-hoc diagnostics, not replacement benchmark results.

**What completed.** The [manifest](../runs/v1_2/manifest.json) specifies nine models, one independent authoring trial each, up to three rounds, 16,384 maximum completion tokens per request, and requested low reasoning. Each completed policy received twelve final games: four each against random, greedy, and Stockfish at its nominal 1320 setting and depth 6. That setting is not a measured human Elo rating.

The guide cap was 1,000 words, with 3,000 provisional work units per move, no cumulative game cap, and a 200-ply horizon. Authoring feedback used 32 synthetic development positions, four execution checks, and eight public games, including four elementary rook/queen conversions. Final position evaluation used a separate frozen set of eight synthetic positions from four source games. There were no human observations. All completed reports correctly mark usability unmeasured and publication eligibility false.

**Original results.** Game score counts a draw as half a win; it is different from win percentage. The v1_1 column compares the same model's previous artifact, under the previous protocol.

| Model | Wins / draws / losses | v1_2 score | v1_1 score | Turns hitting move budget | Guide words | Reported authoring cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Grok 4.6 | 6 / 3 / 3 | 62.5% | 41.7% | 44/431 = 10.2% | 855 | $0.0345 |
| GLM 5.3 Flash | 2 / 6 / 4 | 41.7% | 37.5% | 183/473 = 38.7% | 891 | $0.0046 |
| Kimi K3 | 2 / 6 / 4 | 41.7% | 29.2% | 0/463 = 0% | 757 | $0.3227 |
| Gemini 3.7 Flash | 1 / 5 / 6 | 29.2% | 25.0% | 394/408 = 96.6% | 807 | $0.0381 |

Opus 5, GPT-5.6 Sol, Fable 5, Fable 5.1, and GPT-6 Astra each ended with an HTTP 404 infrastructure failure before a model response was saved. They have no evaluated constitution or chess score. Their costs are unknown, not zero.

Across the 48 completed games: **11 wins, 20 draws, 17 losses**, a **43.75% game score** and **22.9% win rate**. Against random the result was 8/8/0; against greedy, 3/10/3; against Stockfish, **0/2/14**. Grok won all four random games and two of four greedy games. Its overall score interval is still very wide, approximately 29.2%–91.7%, and describes game variation for one authored artifact. It does not establish a model ranking.

**What improved, accounting for the changed sample.** Comparing all of v1_1's eight completed models with v1_2's four would exaggerate progress. For the same four models, the previous result was 6 wins, 20 draws, and 22 losses: **33.3% → 43.75% game score**, with five additional wins.

Removing the cumulative game allowance explains part of the improvement. There were seven procedure forfeits among these four models in v1_1 and **none in v1_2**. There were also no final-game wall-clock timeouts or ply-limit truncations this time.

There is some improvement beyond removing that cap. The [previous postmortem](v1_1-postmortem.md) reran the old policies against the same deterministic random/greedy opponents with a nonbinding game allowance. For these four models, those 32 games produced 6 wins, 22 draws, and 4 losses, a 53.1% score. The new policies produced 11 wins, 18 draws, and 3 losses, a **62.5% score** against those opponents. Several authoring and semantic changes happened together, so this small comparison does not identify which change caused the gain. Stockfish is excluded from this diagnostic because its weakening is not controlled by the Python seed.

Execution improved unevenly. First-legal fallback fell from 11.1% to **3.8% of turns** in the matched four-model comparison. But move-budget stops increased from **19.0% to 35.0%**. A budget stop can return a fully scored partial candidate without using fallback; finishing games does not mean completing the advertised search. Grok and Kimi improved substantially here, while GLM and especially Gemini regressed.

**The sweep lost five models at the provider boundary.** The newly strict request configuration sends `provider.require_parameters=true` alongside reasoning, temperature, and seed. OpenRouter documents that this excludes providers that do not support every supplied parameter. A compatibility or routing problem is therefore a plausible explanation for the five failures, but the saved 404 exceptions do not establish the cause. Model availability or account routing could also be involved. [OpenRouter provider-selection documentation](https://openrouter.ai/docs/guides/routing/provider-selection#requiring-providers-to-support-all-parameters).

Our [request code](../src/chessbench/v1/author.py) calls `raise_for_status()` before checkpointing the request and response. Consequently, the specific HTTP response bodies were lost. Introducing strict routing without capability preflight and useful HTTP error capture was an incomplete fix. The new infrastructure-failure classification is correct, but it cannot tell us why these models failed. Fable 5.1's previous refusal behavior was not retested successfully.

Before another sweep, resolve supported settings for each model/endpoint, freeze and report the effective request configuration, and save sanitized HTTP errors plus request hashes. Keep essential controls explicit. Silently dropping unsupported settings would make the comparison difficult to interpret.

**Iteration still mostly repaired syntax.** The twelve saved responses contained six valid policies, two JSON parse failures, three validation failures, and one output truncation.

| Model | Round 1 | Round 2 | Round 3 | Selected |
| --- | --- | --- | --- | --- |
| Grok | Malformed JSON | Identical malformed JSON | Valid | 3 |
| Gemini | Valid | Valid, much cheaper to execute | Invalid boolean condition | 1 |
| GLM | Definition name too long | Invalid lookup field | Valid | 3 |
| Kimi | Token limit, no policy text | Valid | Valid | 3 |

Only **Gemini and Kimi** produced more than one usable draft and could revise a policy after seeing its chess feedback. Grok and GLM first became valid on their final round. Grok's first two policy texts were byte-identical despite receiving the parser error. The same four models produced eight valid responses in v1_1, versus six now; low reasoning did not establish better authoring reliability.

Recorded cost was **$0.400**, versus $0.652 for the same four models previously, about 39% lower. The five failed trials have no usage records. Reasoning still represented 19,078 of 30,551 reported completion tokens, or 62.4%. Kimi's first response spent all 16,384 reported completion tokens on reasoning and contributed $0.258, almost two-thirds of the known total cost. Its provider changed from Phala to Chutes for subsequent rounds. No response reported effective reasoning settings, so a requested `low` setting is not proof of a consistent enforced allowance.

I would keep iterative authoring, but separate bounded format repair from substantive chess revision in the protocol and reporting, under a declared total cost/token ceiling. Supply a schema or validated minimal example where supported, return precise error locations, and flag repeated identical invalid output. Report how many actual feedback-driven revisions occurred. Adding more nominal rounds alone does not resolve this failure mode.

**The incumbent selector preserved the wrong tradeoff for Gemini.** Round 1 hit the work limit on **all 32 development positions**. Round 2 finished all 32 and was shorter. The public games scored identically at 75%: round 1 had 5 wins, 2 draws, 1 loss; round 2 had 4 wins, 4 draws, 0 losses. The prespecified selector preferred raw wins before game score, completion, or guide length, so round 1 survived.

I separately evaluated the rejected round 2 against the same eight final random/greedy games:

| Diagnostic comparison | Selected round 1 | Rejected round 2 |
| --- | ---: | ---: |
| Wins / draws / losses | 1 / 5 / 2 | 3 / 5 / 0 |
| Game score | 43.75% | 68.75% |
| Turns hitting budget | 297/302 = 98.3% | 1/408 = 0.25% |
| First-legal fallback turns | 25 | 0 |
| Final position accuracy | 5/8 | 6/8 |

The [separate diagnostic report](../runs/v1_2-postmortem/gemini-round-2/report.json) leaves the original score untouched. Eight post-hoc games cannot establish general superiority, and no Stockfish games were rerun. They do expose a consequential selection weakness that was already visible in development feedback. Simply putting game score first would still leave a tie here; completion must have a meaningful role. Use an explicit feasibility criterion and compare strength, completion, and work together, preserving candidates with useful tradeoffs. Calibrate any human feasibility threshold with people.

**Winning positions still turn into draws, and bounded scans can conceal missed tactics.** Nineteen of twenty final draws were repetitions; one was stalemate. Seventeen ended with the policy materially ahead, by between 7 and 37 points using ordinary 1/3/3/5/9 values. These are material leads, not engine-proved forced wins, but they make conversion a clear development target.

Kimi won **all eight public development games**, including all four elementary conversions. It then won only two of eight final random/greedy games. Its final policy completed every recorded turn without exhausting its work allowance, yet missed mate in one on **five turns in two games**.

The mechanism is precise: its “Take checkmate now” rule scans only the first 40 legal moves in the specified square order. In every missed-mate position, every mating move was beyond that prefix. For example, with `Qf8#` available, Kimi played `Be7`; the mating moves were candidates 45, 47, and 50. The rule finished normally and moved on.

Changing only that rule's scan limit to 218 in a diagnostic copy found mate in all five positions, using **1,400–1,859 of the same 3,000 work units**. This establishes the cause of those five misses, not the game score of a revised policy. It also shows why budget-stop rate alone is insufficient: a cheap procedure may finish because it never inspected the relevant moves.

The next development suite should include crowded winning positions, many legal moves, repetition traps, stalemate avoidance, and varied endgame orientations. Instrument tactical coverage and candidate ordering. The architecture needs an affordable, explicit way to prioritize checks, captures, and other forcing candidates. Increasing every scan cap would not address human effort or guarantee affordable completion.

**The constitutions are still untested as human instructions.** Kimi is the most promising simplicity candidate: three definitions, three rules, and no work-limit stops. Grok has the strongest observed chess score. Neither has human execution evidence.

Their actual procedures also deserve semantic review. [Grok's guide](../runs/v1_2/x-ai--grok-4.6--development/trial-01/evaluation/guide.md) checks whether a destination is attacked on the original board, which does not guarantee safety after moving. Its check-escape rule examines whether the opponent is in check after a legal evasion, unintentionally excluding counterchecking evasions. Its “Develop or castle safely” rule prefers castling but gives every other qualifying move the same score; there is no development preference. These are mismatches between the chess intention suggested by names and the implemented procedure. The renderer reproduces the AST, but that alone does not make the chess meaning correct.

On the starting position, Kimi performs 40 imagined moves and 252 inspections; Grok performs 40 and 372. GLM performs 60 imagined moves. Gemini's selected draft reaches the work cap after completing only one final candidate evaluation. These are interpreter counts, not measured human seconds, but they identify what an execution pilot must investigate. Short guide length does not establish manageable work.

The next milestone should be **a small human execution and assistance pilot**, using corrected Kimi/Grok candidates, a simple human-authored guide, and an unaided control. Define the intended participants, allowed assistance, and time control; measure comprehension, agreement with permitted moves, errors, decision time, and paired game outcomes. Human choice among permitted moves may differ from the bot's canonical first choice, so measure that explicitly. Keep usability and chess strength as separate reported outcomes until there is evidence for combining them.

**Priorities before spending on another broad run:**

1. Repair provider capability handling and HTTP diagnostics so the planned models can actually participate.
2. Separate format repair from chess revision, and verify reasoning/output controls at the endpoint level.
3. Make completion and effort consequential in candidate selection; preserve useful alternatives for review without consulting final-test scores.
4. Add tactical coverage and diverse conversion diagnostics, and make board perspective explicit in safety/check rules.
5. Run the small human pilot. Then expand final testing to representative human-game positions and multiple independent authoring trials for promising configurations.

One trial per model remains useful for development smoke tests. It cannot support a reliable model ranking. More trials will become worthwhile after these failures are fixed; they are not a substitute for observing people use the guides.

**Audit and limits.** The audit checked 14 manifest fingerprints, 74 sealed artifacts, and 12 saved request hashes, and verified feedback forwarding, incumbent selection, guide rendering, and game-summary reconstruction. All nine initial prompt hashes matched, and all fourteen manifests named the same source hash, `fe1b844d80cf7bed63ca025ed5c6eca29e1688ede9cb88f18c899c5460905108`. This resolves the mixed-source concern from v1_1 for this run.

All **2,982 recorded decisions** replayed exactly: 1,775 final-game turns, 983 development-game turns, 192 development-position decisions, and 32 final-position decisions. Move, rule, permitted set, status, effort, and error matched. The audit verified that the 113 original input files it checked were unchanged afterward. The original comparison checksum remains `f3ff586428222827639e6854f8018329e056de475b3cf0f45424fbde359200ef`.

The original 48 final games, 48 development games across six valid drafts, and eight new diagnostic games are distinct datasets. The eight final positions are shared across models and come from only four source games. Post-hoc tests reuse final evaluation material and must not become retroactive leaderboard scores. No human performance, calibrated Elo, or broad model superiority is established by this run.
