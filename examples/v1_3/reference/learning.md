# Learning Classical reference

Use a fixed 60-minute familiarization session: 20 minutes reading, 20 minutes worked positions, then 20 minutes applying the playing card. Later sessions measure practice and transfer separately. This is a proposed training protocol, not evidence that sixty minutes is sufficient.

Read the recognition procedure before using a concept as a shortcut. All numerical material comparisons use pawn 1, knight/bishop 3, rook 5, queen 9. A ply is one move by one side. Checks, captures, and promotions are candidate cues, not guarantees of good play.

**Material advantage** (`ahead`): Your material balance is greater than zero, using 1/3/3/5/9 values.

**Capture** (`capture`): The move removes an enemy piece, including en passant.

**Captured material** (`capture_value`): Read the captured piece's value: pawn 1, knight/bishop 3, rook 5, queen 9; otherwise 0.

**Castling** (`castle`): The legal move castles the king and rook.

**Move toward the centre** (`centralization`): Compare doubled Manhattan distance to the board centre before and after the move; positive means closer.

**Central control balance** (`centre`): For d4, e4, d5, e5, count squares attacked by you minus squares attacked by the opponent.

**Develop a minor piece** (`development`): Move your knight or bishop from its original starting square to a square off the back rank. A returned or replacement piece can satisfy this geometric definition; it is not a history of development.

**Development balance** (`development_balance`): Count opposing knights/bishops still on original squares, then subtract your count.

**Sparse ending** (`endgame`): There are at most six pieces other than pawns and kings across both sides. A fixed phase convention, not a claim that every such position is simple.

**Fork pattern** (`fork`): Imagine the move. The moved piece geometrically attacks at least two enemy pieces, counting the king. A pattern, not a promised material gain. Pinned attackers and defended targets can make a fork ineffective.

**Lesser fork target** (`fork_value`): For a fork, compare the two most valuable attacked enemy pieces and use the lesser value; treat a king target as above a queen. Otherwise 0. The opponent may escape both threats. Verify important forks with a calculation.

**Gives check** (`gives_check`): Imagine the move; determine whether the opponent's king is attacked.

**Gives checkmate** (`gives_mate`): Imagine the move. The opponent must be in check and have no legal reply. Checking moves must be found across the whole board; a prefix is not a complete mate check.

**Gives stalemate** (`gives_stalemate`): Imagine the move. The opponent has no legal reply and is not in check.

**Side to move is in check** (`in_check`): Determine whether the king of the side whose turn it is is attacked.

**Opposing king near the edge** (`king_confinement`): Take 7 minus the opponent king's distance to its nearest board edge. Use while converting an advantage; it does not by itself avoid stalemate.

**Opposing king's legal destinations** (`king_mobility`): Give the opponent the turn on the imagined board and count legal moves by their king. A recognition cue for confinement; always check stalemate separately.

**King support** (`king_proximity`): Take 7 minus the Chebyshev distance between the kings, so larger means closer. Use in suitable endings, not as a general opening preference.

**King shelter balance** (`king_safety`): For each king, count adjacent friendly pawns and subtract adjacent squares attacked by the enemy; compare your result with the opponent's.

**Material balance** (`material`): Count once: your piece values minus the opponent's, using 1/3/3/5/9 and kings 0. Along an imagined line, update only for captures and promotions; quiet moves preserve the balance.

**Moving piece value** (`moving_value`): Read the moving piece's material value; king 0 is a counting convention, never permission to lose it.

**Promotion value** (`promotion_value`): Read the promoted piece's value, or 0 if this is not a promotion.

**Repeats a position** (`repeats`): Imagine the move; the resulting position has already occurred in the game.

**Immediate safety** (`safe`): Imagine the move; no legal opponent reply captures the moved piece. This does not prove that the move avoids mate or preserves the other pieces.

Worked examples and counterexamples:

![fork before the move](boards/fork.svg)

Nf7+ attacks the king and queen. The fork pattern is present; neither can capture the knight immediately.

![unsafe-fork before the move](boards/unsafe-fork.svg)

Nf7+ is still a fork, but ...Rxf7 captures the knight. Recognizing a fork is not the same as winning material.

![pin before the move](boards/pin.svg)

Re1 pins the knight to its king. Moving the knight off the e-file would expose check.

![development before the move](boards/development.svg)

Nf3 develops a knight from its original square and brings it closer to the centre. Na3 also develops it, with less centralization.

![stalemate before the move](boards/stalemate.svg)

Qf7 leaves the opposing king without a legal move but does not give check: stalemate, not checkmate.

Practice: explain why the unsafe fork fails; find a legal alternative; distinguish checkmate from stalemate; then apply every rule to an unfamiliar position. Record concept errors, missed candidates, unfinished lines, lookups, and time. Repeat on new positions after practice and again after a delay. Human outcomes must be observed, not filled from the interpreter.
