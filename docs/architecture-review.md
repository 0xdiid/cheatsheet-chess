**Chessbench architecture review — September 9, 2026**

The project has a working experimental pipeline, but it has not yet established the claim that an average person can use a model's constitution to play better chess. The main gaps are measurement and execution semantics. I would keep the session runner, opponent adapters, game records, and reporting scaffolding, while replacing the constitution compiler, effort accounting, and ranking contract.

Working target: a casual player who knows the rules, consults a printed guide, and plays against comparable casual players. Specify the population, training allowance, reference materials, time control, and opponent pool before claiming success. “Average human” and “win” do not yet define an experiment.

**What the current evidence establishes**

All 82 existing tests passed. I inspected the available saved run, replayed the example and generated bots on the current suite, tested accounting boundaries, and reran the human-budget example's probe using the existing label cache. No paid model calls were made. Existing source, suites, and saved reports were not edited for this review.

Only one completed model trial is available locally. Repeated leaderboard rows for it are not independent trials, and the other recorded model attempts failed for missing credentials. These observations diagnose this implementation; they do not establish a ranking of models or a limit on what models can achieve.

| Observation | Result | Interpretation |
| --- | --- | --- |
| Saved generated constitution | 631 words; 8 definitions; 1 rule | The algorithm lives predominantly inside definitions. Rule count does not describe its complexity. |
| Saved ladder run | 1,227 timeouts in 1,379 bot moves; nominal rating 478.7 | Most moves came from referee fallback. This cannot isolate the author's chess knowledge. |
| Saved probe | 391 forfeits in 400 entries; accuracy 1.75% | The result is dominated by execution failure. |
| Generated bot replay, budget 300 | 9 legal responses in 395 distinct positions | Reproduces the failure pattern. |
| Same generated bot, meter disabled | 395 legal responses in 395 positions | Accounting and compilation materially affect whether the policy executes. This does not measure uncapped strength. |
| Original reference bot, budget 300 | 59 legal responses, 98 no-rule responses, 238 timeouts | Even the starting position times out. Its exhaustive mate check is expensive. |
| Human-budget example, budget 300 | 395 legal responses in 395 positions | A usable automatic baseline exists. Human usability remains untested. |
| Human-budget example, existing probe labels | 49.75% within 20 cp of best; random baseline 25.75%; score 16.1 | Encouraging under the present metric, subject to the label and scoring problems below. This is not a win rate. |

The replay suite contains 400 class entries but only 395 distinct positions. The current holdout has 390 distinct positions and no exact EPD overlap with the main suite. That is a useful start, but there are no source-game identifiers proving independence between the splits.

The human-budget constitution currently measures 203 words, although the README calls it 144 words. Its observed peak effort was 333 under a nominal budget of 300. The runtime permits successful returns above the budget until the 1.5× hard-stop boundary; this result does not prove compliance with an exact 300-step limit.

**1. Human usability needs its own measurement**

The current headline in `scoring/score.py:chessbench_score` combines engine agreement, a random baseline, and word count. It contains no human observations and no ladder result. The older composite combines nominal Elo, execution deductions, and length. Neither measures whether a person can understand or apply a rule.

A short definition can contain an expensive algorithm. “Choose the best three moves” still requires discovering and comparing the candidates. Sorting 40 numerical evaluations, tracking several hypothetical boards, and remembering previous decisions can be hard even when no new Python board call occurs. Conversely, a few extra words or a worked example may make a guide easier to follow and reduce errors.

Measure these separately:

| Dimension | Automated development measurement | Human validation |
| --- | --- | --- |
| Playing strength | Game score against a fixed opponent pool; tactical mistakes; conversion rate | Assisted game score against matched opponents |
| Execution fidelity | Deterministic rule traces and conformance tests | Correct rule selection, predicate answers, and permitted move selection |
| Work required | Candidates inspected, comparisons, imagined plies, live memory, lookups | Decision time, error rate, lookups, and abandonment |
| Learnability | Definition dependencies and reference size | Training time, comprehension, and later retention |
| Practical benefit | Useful only as a provisional prediction | Improvement over unaided players and an ordinary chess-advice guide |

Interpretability research provides a useful precedent: human simulation, verification, and counterfactual tasks reveal different kinds of difficulty, and newly introduced concepts can matter more than repetitions. This supports measuring use directly rather than assuming word count captures it. [Lage et al., 2019](https://arxiv.org/abs/1902.00006).

Start with roughly 12–20 target users as a usability pilot, not as evidence sufficient for a definitive strength claim. Give them a fixed training allowance and matched unseen positions. Measure whether they can identify concepts, apply rules, and finish decisions. Compare a candidate guide with a fixed conventional advice guide. For a later causal game study, stratify by baseline ability and randomize parallel groups; a player cannot unlearn a guide for a clean post-training unaided crossover. Use pilot variability to size that study and report uncertainty clustered by participant and source game.

Keep two distinct uses visible: faithfully executing the constitution, and using it as advice while retaining personal judgment. Both are valuable, but human discretion must not be counted as faithful execution of the bot's policy.

**2. Replace the LLM compiler with one canonical executable constitution**

Today the builder is asked to have “no chess opinions,” but there is no mechanical enforcement or semantic conformance check. Nested `conditions` can be exceptions, restrictions, or tie-breakers. Definitions can be whole programs. The smoke test checks only whether one starting-position response is legal or absent.

The saved build makes the problem concrete. Its constitution says to store board information and reuse it; the bot repeatedly reads squares in its evaluation helpers. Its private `WorkBudget` disagrees with the external meter. It also creates `move_history = []` every turn, despite a rule using the preceding eight turns. The build report still claims full implementation.

Use a typed, declarative representation as the authoritative artifact. Models author definitions and rules in that representation. A deterministic renderer produces the human guide; a deterministic interpreter executes exactly the same representation. An LLM can assist with drafting, but it should not decide execution semantics during scoring.

```mermaid
flowchart TD
    A[Model authors definitions and rules] --> B[Typed constitution and validator]
    B --> C[Deterministic human guide renderer]
    B --> D[Deterministic policy interpreter]
    C --> E[Human comprehension and assisted play]
    D --> F[Game evaluation and position diagnostics]
    D --> G[Rule traces and work measurements]
    E --> H[Strength and usability results]
    F --> H
    G --> H
```

The representation should give explicit meanings to guards, candidate sources, filters, preferences, tie-breaks, stopping, and fallback. Let definitions compose predicates over squares, pieces, moves, positions, and bounded history. Detect undefined references and dependency cycles before execution. Put finite bounds on loops, candidate scans, and imagined continuations. Reject unsupported or ambiguous constructs with actionable feedback.

Do not bake strategy into the interpreter. If “outpost,” “safe,” “development,” or an evaluation weight affects a decision, its operational meaning must be authored in the constitution or declared as shared prior knowledge in that benchmark track. Underlying chess legality is infrastructure; deciding which moves are promising is part of the policy being measured. Publish the primitive library and keep versioned changes visible, since its expressive choices constrain what the benchmark can discover.

A rule can be presented as a card containing its trigger, bounded procedure, exception, and stopping point. Its runtime trace should show which squares and pieces satisfied each predicate, which candidates were rejected, and why the selected move prevailed. This enables both debugging and human comprehension tasks. The trace must come from execution, not a separate explanation model.

For outposts specifically, the current vocabulary example asks whether an enemy pawn can attack a square after *any sequence* of legal pawn moves. Mechanical decidability is insufficient: the recognition procedure must also be affordable. A constitution may instead define a deliberately limited concept such as a square supported by a friendly pawn and safe from pawn attack now and after one pawn push. Label that limitation plainly and test its recognition separately from whether moving a knight there is wise.

An exact bot tie-break can be retained for reproducibility. Human compliance should accept the constitution's permitted set of equally valid moves unless that tie-break is explicitly taught and included in the human procedure.

**3. Meter the declared procedure at the interpreter boundary**

The current meter patches selected `python-chess` methods. In direct checks, `piece_map()` cost 32 steps and `attackers()` cost 6, while `pieces_mask()`, `attackers_mask()`, `attacks()`, and raw bitboard reads cost zero. Equivalent information therefore receives different prices. Parsing the FEN and computing independently can also move work outside the patched API.

The replacement interpreter should own all board access and all policy computation. Before each semantic operation, reserve its cost; if the budget is insufficient, use the constitution's explicit stopping rule. Do not patch clocks or depend on generated Python to maintain an honest account. Retain a real wall-clock timeout as a separate implementation safeguard.

Record an effort vector before forcing it into one scalar: board inspections, candidate discovery, predicate evaluations including failures, comparisons, hypothetical plies, maximum branch depth, memory items, and glossary lookups. A shortlist of three does not make an exhaustive ranking scan free. Derived concepts expand into their component operations; simply naming a long algorithm must not reduce its cost.

Start with provisional costs, test whether rankings change under plausible alternatives, and fit time/error estimates from the human pilot. Memory reuse and perceptual recognition need evidence appropriate to the target users. Avoid claims such as “300 steps equals three minutes” until calibrated. Include a game-level time budget as well as move-level limits.

**4. Rank strength and usability independently before choosing a winner**

Publish the tradeoff between strength and human usability. Offer fixed learning/reference and execution-budget tiers, and rank strength within each eligible tier. Report whether the usability result is observed in people or only predicted by the cost model.

For the project's eventual central claim, the primary outcome should be assisted game performance and improvement against controls, with confidence intervals. A fast automatic development leaderboard can use interpreter game score plus validated usability estimates, clearly labeled as a surrogate. Do not let a short but unusable rulebook win solely through a word-count divisor. Conversely, a readable example should not lose automatically because it adds words.

Strength evaluation should include full games and diagnostic positions. Full games test survival, repetition, plans, and conversion. Position diagnostics locate weaknesses and offer faster development feedback. Keep tactical mistakes, mate misses, material loss, endgame conversion, and per-class performance visible rather than relying exclusively on the 20-centipawn threshold.

Use several opponent styles, including human-move models as an additional opponent family. Maia is trained to predict human choices at different skill levels, making it relevant to the target opponent distribution; its existence does not validate the usability of a constitution. [Maia research team](https://csslab.cs.utoronto.ca/blog/2020/08/24/maia_chess_kdd/).

Nominal ladder Elo remains useful internally, but must not be interpreted as a human rating. Stockfish documents its UCI_Elo calibration at 120s+1s against an engine rating scale; the current depth-8 games do not reproduce those conditions. Its weakened play is also randomized, so the referee's Python seed does not establish exact game reproducibility. Freeze engine versions and settings, record actual games, and report empirical opponent results. [Stockfish UCI documentation](https://official-stockfish.github.io/docs/stockfish-wiki/UCI-Protocol-and-Stockfish-Commands.html), [Stockfish weakening mechanism](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html#how-do-skill-level-and-uci_elo-work).

**5. Make evaluation data and failure semantics trustworthy**

The following issues should be addressed before collecting a larger leaderboard:

| Current behavior | Required change |
| --- | --- |
| `Labeller.evaluate()` clips both positions to ±1000 before calculating loss | Preserve raw values, calculate the difference first, and cap the reported loss afterward. Handle mate separately. A move from +2500 to +1200 currently appears to lose zero. |
| Root and successor positions are searched separately | Compare moves under a consistent root protocol; repeat or flag unstable labels near the threshold. Engine WDL can be another diagnostic, but is calibrated to engine self-play rather than casual humans. |
| A ply cap becomes a draw | Mark truncation separately; extend or adjudicate under a published rule and report sensitivity. The saved run had 6 such games out of 28. |
| Bot requests contain only FEN | Include initial position, move history, game ID, and explicit per-game reset. Board-only replay cannot implement repetition/history rules faithfully. |
| Overlong constitutions are trimmed | Reject or request repair before the sealed evaluation. One 1,200-word rule survives the current 1,000-word cap unchanged; dropping definitions can also invalidate retained rules. |
| Existing `report.json` is reused solely by path | Match an immutable experiment fingerprint before resuming. Include source, constitution, model/provider settings, prompts, budgets, suite, interpreter, and engine hashes. |
| Label cache keys contain EPD and depth only | Include engine/version/options and relevant history state; version and freeze labels and baseline estimates together. |
| Suites are positions drawn from ladder games, with no source IDs | Add source-game metadata and split by game, with related positions kept together. Supplement with representative casual-human positions and separate targeted challenges. |
| Broad class labels overlap | Evaluate each distinct position once, retain multiple tags, and declare the weighting. Bootstrap by source game rather than treating entries as independent. |
| Trial exceptions disappear from headline averages | Separate infrastructure failures, invalid submissions, and valid weak policies; publish completion rates and rerun infrastructure failures consistently. |
| A subprocess and PATH shim are described as isolation | Use enforceable filesystem/network/process restrictions for author tools and any legacy generated code. A working directory and blocked command name do not seal the evaluator. |

An additional implementation issue: `cmd_suite --exclude` feeds the whole JSON document to `suite_positions`, although new suite files wrap positions under `positions`. Route it through `load_suite`. Rebuildable splits need that path to work.

The present probe is also selected for positions where the fifth-best move is substantially worse than the best. Keep that as a challenge set, alongside a representative distribution. It is not an unbiased sample of the positions casual users encounter. The single seeded random move per position makes the floor repeatable, but still noisy; estimate the random expectation across legal moves or multiple draws.

Allow feedback on a public development suite and compiler diagnostics in an explicitly budgeted development track. Preserve a separate single-submission track if measuring unaided rule invention matters. Seal final tests. Denying all evaluation feedback during development is unnecessary for measuring whether models can discover effective constitutions; the feedback allowance simply needs to be part of the benchmark specification.

**Recommended implementation sequence**

1. Freeze the current experiment as v0 and retain its results as exploratory. Fix report fingerprints, label arithmetic, failure classification, truncation reporting, and history transport. Stop treating existing scores as evidence of human usability.
2. Build a minimal declarative interpreter and guide renderer. Port the existing examples manually as fixtures. Add semantic conformance tests, deterministic traces, exact stopping behavior, and complete operation accounting. Keep the old LLM builder only as an experimental comparison while transitioning.
3. Test several small, distinct constitutions with target users. Use observed comprehension, time, and errors to revise both the language and the effort model before expanding the language substantially.
4. Run models against the frozen contract, publish strength/usability tradeoffs with uncertainty, and validate promising constitutions in a larger controlled game study.

The next useful milestone is one constitution that people can execute reliably within the chosen time control and that produces measurable benefit over ordinary advice. The current code can support reaching that milestone, but it has not demonstrated it yet.
