# Learning First legal move

Use a fixed 60-minute familiarization session: 20 minutes reading, 20 minutes worked positions, then 20 minutes applying the playing card. Later sessions measure practice and transfer separately. This is a proposed training protocol, not evidence that sixty minutes is sufficient.

Read the recognition procedure before using a concept as a shortcut. All numerical material comparisons use pawn 1, knight/bishop 3, rook 5, queen 9. A ply is one move by one side. Checks, captures, and promotions are candidate cues, not guarantees of good play.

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
