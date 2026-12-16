# A bounded pawn-shelter concept demonstration

Use this guide on your turn. ‘Me’ means you throughout an imagined line; the side to move changes after each imagined move.

Discover moves piece by piece: inspect source squares a1, a2, …, h8. For each piece of the side to move, list its legal moves matching the requested source (all moves, captures, or a named piece type). Order that piece's destinations in the same square order, then promotions bishop, knight, queen, rook. Finish listing the inspected piece before stopping at the requested candidate limit. Discovery, storage, and ordering count as work, including discoveries beyond that limit. Repeat discovery when a new rule requests it. Attacks include pinned pieces; attack is not the same as a legal capture.

Evaluate numbered rules in order. Move to the next rule only if its condition fails or it has no qualifying candidate. Check paired conditions left to right, stopping when their answer is known. Every square loop visits at most 64 squares; an ‘exists’ check stops at its first witness.

## Definitions

**Short-term pawn shelter after our move (square: square)**: ((4 ≤ rank of square, counted from me's side) and ((rank of square, counted from me's side ≤ 6) and ([there is a square pawn_square, scanning a1–h1, a2–h2, through a8–h8: (pawn_square contains my piece and ((piece on pawn_square (none if empty) equals pawn) and the piece on pawn_square attacks square))] and (not ([there is a square pawn_square, scanning a1–h1, a2–h2, through a8–h8: (pawn_square contains an opponent piece and ((piece on pawn_square (none if empty) equals pawn) and the piece on pawn_square attacks square))]) and not ([among the first 218 legal moves in the stated order, there is a move reply for which (source square of reply contains an opponent piece and ((piece on source square of reply (none if empty) equals pawn) and (not (reply is a capture) and [imagine reply; evaluate the piece on destination square of reply attacks square in that position; then restore])))]))))).

## Rules

1. **Consider a knight move to a short-term pawn shelter** (shelter). When yes, discover up to 218 legal knight moves. Keep a move only if (piece on source square of move (none if empty) equals knight).

   Prefer the move with the highest value of [if [imagine move; evaluate Short-term pawn shelter after our move(destination square of move) in that position; then restore], use 1; otherwise use 0]. Equally preferred moves are all permitted; the bot takes the first in the stated order.

## Stopping

If no rule supplies a move, use the first legal move discovered at the start of the turn.

When work runs out, use the best fully scored candidate of the current rule, if one exists; otherwise use the first legal move discovered at the start of the turn. Preliminary shortlist scores are not completed final scores.

If the fallback is first-legal, discover and retain it before evaluating any rule. If that discovery cannot be afforded, no fallback is available. Never begin an action you cannot finish within the remaining allowance. Square/piece observations, arithmetic, comparisons, glossary lookups, memory, and imagined moves all count. The current allowance is an experimental work measure; it has not been calibrated to human minutes.

Allowance: 1500 work units per turn; no cumulative game-work cap; at most 256 live memory slots. Stop before an unaffordable operation or memory allocation. Reserve imagine and restore together. Tariff: arithmetic=1; attack=6; comparison=1; history=15; imagine=10; inspection=1; legal_move=2; logic=1; lookup=2; memory=1; restore=2; terminal=8. Each evaluated expression costs logic, plus its operation cost. Constants, variables, branches, and boolean short-circuiting add no other cost. Each generated legal move costs legal_move and one memory slot; each inspected square costs inspection. Order each piece's discoveries by reverse-order insertion; charge comparison per insertion test. Each accepted candidate, bound loop, and definition parameter costs one memory slot. Release rule memory on advancing rules; release loop/parameter memory on return; retain the fallback. Square/move-loop visits cost inspection; sums cost arithmetic per addition. Preferences and shortlist insertion tests cost comparison. Capture facts cost inspection+legal_move. History costs history plus inspection for every recorded ply. The initial terminal check costs terminal. Arithmetic/rank/file, comparisons/not, lookups/calls, attacks, board inspections, and terminal predicates use their named tariffs. Move facts retain their discovery position through imagined continuations; board queries use the current position. Only imagine a move in its discovery position. The facilitator tracks this experimental accounting during execution pilots. Record counting difficulties; these costs are not calibrated to human time. Automated safeguards: 5 seconds per decision, 400 plies per game; a game reaching the ply limit is unfinished unless the board is already terminal.
