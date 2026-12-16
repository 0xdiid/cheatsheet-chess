# Shared principles

Follow the rules in order. The first rule with a qualifying move decides. Within a preference list, use the next preference only to break a tie. Recognize candidates across the whole board before limiting a calculation's shortlist. In candidate filters and preferences, position concepts describe the board after that candidate move; rule triggers describe the current board.

1. **Take checkmate.** Consider checks satisfying Gives checkmate.
   Take the first qualifying move in the published square order.

2. **Take safe material.** Consider captures satisfying (Immediate safety; and not Gives stalemate; and not Repeats a position).
   Prefer higher captured material; then lower moving piece value.

3. **Confine the king and bring support.** If (sparse ending; and material advantage), consider all legal moves satisfying (immediate safety; and not gives stalemate; and not repeats a position).
   Prefer higher material balance; then lower opposing king's legal destinations; then higher opposing king near the edge; then higher king support.

4. **Castle or develop toward the centre.** Consider all legal moves satisfying (Immediate safety; and not Gives stalemate; and not Repeats a position).
   Prefer higher promotion value; then castling; then minor-piece development; then higher move toward the centre.

5. **Preserve material and avoid repetition.** Consider all legal moves.
   Prefer immediate safety; then avoiding repeating a position; then higher captured material; then higher move toward the centre.

**Ties and stopping:** You may choose any equally preferred final move. The reference bot chooses the first by source square, destination square, then promotion letter. If work runs out during recognition/ranking, retain the best fully examined qualifying move so far. If no rule supplies one, use the first legal move in square order. During a calculation, use its completed-comparison rule above. The facilitator tracks the experimental limits in execution.md; they are not human time estimates.
