### The effort budget

Your rules are executed by a person, not a machine. Each move, your bot may
spend {EFFORT_BUDGET} steps of by-hand work, where a step is one deliberate act
at the board:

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

For scale: listing the legal moves in a typical middlegame costs 60 to 80
steps, and reading every piece on a full board costs about 32. Note the two
prices for a terminal check: asking "does this move let them mate me" or "does
this stalemate them" is cheap whenever the answer is no, which is nearly
always, so ordinary safety rules are well within budget. When the budget
runs out mid-thought your bot is cut off exactly as if it had run out of clock,
so it plays whatever move it had settled on by then -- and if it had not
settled on one yet, it forfeits the move to a random one and takes the quality
deduction.

This is the binding constraint of the benchmark. A rule that says "search all
replies to all moves" cannot be followed by a person and will not be followed
here. What fits is judgement that is cheap per move: a few candidate moves
looked at properly, differences noticed rather than whole boards re-counted,
and terms that reuse work you have already paid for. Rules that earn their
keep at 200 steps are worth far more than rules that would be correct at a
million.
