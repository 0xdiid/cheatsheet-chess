# Standard vocabulary

The ONLY terms that may be used without a definition are terms from the formal
rules of chess:

- **Pieces**: pawn, knight, bishop, rook, queen, king. Ownership: "my"/"opponent's",
  White/Black.
- **Board geometry**: named squares (e4), files a–h, ranks 1–8, diagonals,
  adjacent squares.
- **Moves and game state**: move, legal move, capture, check, checkmate, stalemate,
  draw, castling (kingside/queenside), en passant, promotion, whose turn it is.
- **Attack relations**: a piece/square is *attacked* by a piece that could capture
  on it this or next turn per the movement rules; *defended* means attacked by a
  friendly piece.
- Counting any of the above (e.g. "number of legal moves", "number of opponent
  pawns on the e-file").

Everything else is NON-STANDARD and MUST be defined in the glossary before a rule
may use it. Non-exhaustive examples of terms that are NOT standard: material
value/points, development, the center, control, opening names (Sicilian, Scotch
Gambit, ...), gambit, fork, pin, skewer, hanging piece, outpost, weak square,
tempo, initiative, king safety, activity, opening/middlegame/endgame, pawn
structure, passed pawn, open file.

Definitions must be **mechanically checkable**: a literal-minded programmer with a
board representation must be able to test them with no chess judgment. "An outpost
is a strong square for a knight" is not checkable; "an outpost is a square on
ranks 4–6 that is defended by one of my pawns and cannot be attacked by any
opponent pawn on any sequence of legal pawn moves along its file or adjacent
files" is. Definitions may reference other defined terms.
