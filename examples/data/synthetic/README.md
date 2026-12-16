# Synthetic development fixtures

These positions come from the seeded random games in `../synthetic.pgn`. They
test integration and are not representative human-game data.

`development.labels.json` is the frozen Stockfish label artifact from the local
v1 integration run. It evaluates all legal moves at each of the 32 development
positions using 20,000 nodes, then verifies with 40,000 nodes. Its `spec` records
the engine identity, binary hash, options, protocol, and suite hash; the whole
artifact has a content checksum. Reusing it needs no labelling engine invocation.

The root and smoke configurations use this public development pair for default
live authoring tests. The synthetic test split is not passed to the author, and
publication mode rejects synthetic data. Freeze new labels in a new file after
changing positions or the labelling protocol.
