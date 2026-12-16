# Redesign status

| Review recommendation | Implementation | Validation or remaining external input |
| --- | --- | --- |
| Preserve v0 | Checksummed archive, historical README, separate legacy entry point | Archive includes the pre-redesign source, fixtures, suites, cache, and saved results |
| Canonical executable constitution | Typed definitions/rules, custom concepts, bounded source scans, first/best selection, explicit fallback | Type, cycle, depth, precedence, legality, and budget regression tests |
| Deterministic guide and traces | Shared AST; explicit operand boundaries, stable move facts across imagined positions, configured stopping/tariff in the full guide, concrete failure traces | Golden guides, JSON-order stability, capture/en passant/castling/context regression tests |
| Honest work measurement | Reservations before operations, explicit discovery/sorting, arithmetic, memory, lookups, hypothetical plies; cumulative game cap is optional and off by default | Exact caps and rollback tests; cost sensitivity command; human calibration still requires observations |
| Separate strength/usability | Game-score intervals, truncation bounds, diagnostic accuracy, effort/reference Pareto results | Human results stay absent until imported; matching studies can be attached to policy rows |
| Better engine labels | Root MultiPV, raw centipawns, categorical mate, verification search, WDL, exact random baseline | Real Stockfish smoke run and numerical regression tests |
| Representative versus challenge suites | PGN import, source-game splits, history, tags, deduplication, separate challenge derivation | Bundled data is explicitly synthetic; target-population PGNs remain an input |
| Reproducible experiments | Source/configuration/policy/engine/data fingerprints; atomic, checksummed checkpoints; source drift aborts requests/games without discarding paid responses | Resume, mismatch, and mid-request source-change tests; changed source requires a new process/directory |
| Failure classification | Separate provider refusal, truncation, parsing, schema, runtime, and infrastructure outcomes; refusal stops revisions and has no chess score | Fake-provider tests and retained outcomes; missing/excessive token accounting prevents publication eligibility |
| Controlled development feedback | Explicit low reasoning effort; parameter-support routing; public position/game/conversion/mate feedback; declared incumbent selection | Test isolation, concrete errors, runtime-ineligible candidates, round-regression and resume tests |
| Human study | Stratified packets, worksheets, private keys, timing, procedure errors/accounting difficulties, game color/time/control records, retention and calibration | Three prepared pilot candidates; actual recruitment and observations remain external work |
| Human-like opponent | Generic UCI adapter and a Maia/lc0 configuration template with weight hashes and one-node play | Requires a local lc0 binary and Maia weights |
| Enforced legacy containment | Immutable Docker image ID, read-only mounts, no network, non-root user, limits, cleanup | Command construction tested; actual container execution requires Docker/image availability |

The primitive library and cost model are intentionally small and provisional. They can be changed only with versioned experiments. Human testing should determine which operations or guide presentations need revision; the code does not claim that a passing policy is usable by people.

The completed local run and its limits are recorded in [validation.md](validation.md). The default assumption for study preparation is casual adults who already know chess legality; eligibility and baseline ability still need to be established when recruiting.

The v1_1 follow-up is documented in [v1.2 changes and verification](../v1_2-changes.md). The original trials remain preserved and are not reclassified as v1.2 scores.
