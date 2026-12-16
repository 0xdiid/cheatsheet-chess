# Classical reference

Follow the rules in order. The first rule with a qualifying move decides. Within a preference list, use the next preference only to break a tie. Recognize candidates across the whole board before limiting a calculation's shortlist. In candidate filters and preferences, position concepts describe the board after that candidate move; rule triggers describe the current board.

1. **Take checkmate.** Consider checks satisfying Gives checkmate.
   Take the first qualifying move in the published square order.

2. **Answer check after examining replies.** If side to move is in check, consider all legal moves.
   Order by immediate safety; then higher captured material; then giving check. Apply **Check the opponent's replies** to the first 3 candidates.

3. **Verify a fork or forcing capture.** Consider all legal moves satisfying (Immediate safety; and (Fork pattern; or Capture)).
   Order by higher captured material; then higher lesser fork target; then giving check. Apply **Check the opponent's replies** to the first 3 candidates.

4. **Take safe material.** Consider captures satisfying (Immediate safety; and not Gives stalemate; and not Repeats a position).
   Prefer higher captured material; then lower moving piece value.

5. **Confine the king and bring support.** If (sparse ending; and material advantage), consider all legal moves satisfying (immediate safety; and not gives stalemate; and not repeats a position).
   Prefer higher material balance; then lower opposing king's legal destinations; then higher opposing king near the edge; then higher king support.

6. **Castle or develop toward the centre.** Consider all legal moves satisfying (Immediate safety; and not Gives stalemate; and not Repeats a position).
   Prefer higher promotion value; then castling; then minor-piece development; then higher move toward the centre.

7. **Preserve material and avoid repetition.** Consider all legal moves.
   Prefer immediate safety; then avoiding repeating a position; then higher captured material; then higher move toward the centre.

**Check the opponent's replies:** Start by comparing two plies (your move and their reply), then deepen the entire comparison to 3 plies. At your later turns, consider all legal moves, ordered by checkmate; then higher captured material; then giving check; then minor-piece development; keep 3. For the opponent, consider all legal moves, ordered from their perspective by checkmate; then higher captured material; then giving check; then minor-piece development; keep 2. In check, admit all legal evasions before shortlisting. After completing the ordinary depth, try another comparison extending lines after check, capture, up to 5 plies. Limit the entire calculation to 96 visited line positions, including repeated visits while deepening.

Compare resulting positions from your perspective: higher material balance; then higher development balance; then higher central control balance; then higher king shelter balance. Assume the opponent chooses your worst result among the examined replies. A forced win outranks ordinary evaluations and a forced loss ranks below them. A draw has zero positional values and loses an otherwise exact tie to a nonterminal position. If a deeper comparison is interrupted, retain the last fully completed comparison of all shortlisted candidates; if none finished, retain their original order. Unexamined responses remain unknown; this calculation does not prove a move safe.

**Ties and stopping:** You may choose any equally preferred final move. The reference bot chooses the first by source square, destination square, then promotion letter. If work runs out during recognition/ranking, retain the best fully examined qualifying move so far. If no rule supplies one, use the first legal move in square order. During a calculation, use its completed-comparison rule above. The facilitator tracks the experimental limits in execution.md; they are not human time estimates.
