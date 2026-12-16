"""The probe's claims are that its classes are computable properties of a
position, and that its loss arithmetic points the right way. Both are testable
without an engine: a fake labeller stands in for Stockfish so the tests pin the
arithmetic rather than the engine's opinion.
"""

import chess
import pytest

from chessbench.scoring import probe


def test_classes_are_predicates_on_the_position():
    board = chess.Board("8/8/8/4k3/8/4K3/4P3/8 w - - 0 1")
    names = probe.classify(board)
    assert "pawn endgame" in names
    assert "middlegame" not in names
    assert "rook endgame" not in names


def test_opening_and_middlegame_are_disjoint_in_practice():
    start = chess.Board()
    assert "opening" in probe.classify(start)
    assert "middlegame" not in probe.classify(start)


def test_hanging_piece_sees_an_undefended_target():
    # Black knight on d4 is attacked by the white queen and defended by nothing.
    board = chess.Board("4k3/8/8/8/3n4/8/8/3QK3 w - - 0 1")
    assert probe.hanging_piece(board)


def test_hanging_piece_ignores_a_defended_target():
    board = chess.Board("4k3/8/8/2b5/3n4/8/8/3QK3 w - - 0 1")
    assert not probe.hanging_piece(board)


def test_rook_endgame_excludes_other_officers():
    assert probe.rook_endgame(chess.Board("4k3/8/8/8/8/8/4P3/R3K3 w - - 0 1"))
    assert not probe.rook_endgame(chess.Board("4k3/8/8/8/8/5N2/8/R3K3 w - - 0 1"))


def test_promotion_near_triggers_on_an_advanced_pawn():
    assert probe.promotion_near(chess.Board("8/P6k/8/8/8/8/8/K7 w - - 0 1"))
    assert not probe.promotion_near(chess.Board("8/7k/8/8/8/8/P7/K7 w - - 0 1"))


def test_winning_conversion_needs_a_real_edge_and_a_thin_board():
    ahead = chess.Board("4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
    assert probe.winning_conversion(ahead)
    level = chess.Board("3qk3/8/8/8/8/8/8/3QK3 w - - 0 1")
    assert not probe.winning_conversion(level)


class FakeLabeller(probe.Labeller):
    """Scores positions from a table instead of asking an engine."""

    def __init__(self, table):
        super().__init__(engine_path="none")
        self.table = table

    def evaluate(self, board):
        return self.table.get(board.epd(), 0)


def test_loss_is_zero_for_the_best_move():
    board = chess.Board("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    move = next(iter(board.legal_moves))
    board.push(move)
    child = board.epd()
    board.pop()
    # The position is worth +100 to the mover, and after the move the opponent
    # is worth -100 to themselves: nothing was given away.
    labeller = FakeLabeller({board.epd(): 100, child: -100})
    assert labeller.loss(board, move) == 0


def test_loss_counts_what_was_given_away():
    board = chess.Board("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    move = next(iter(board.legal_moves))
    board.push(move)
    child = board.epd()
    board.pop()
    # Worth +100, but after the move the opponent is worth +50 to themselves.
    labeller = FakeLabeller({board.epd(): 100, child: 50})
    assert labeller.loss(board, move) == 150


def test_loss_never_goes_negative_or_past_the_cap():
    board = chess.Board("8/8/8/4k3/8/8/4P3/4K3 w - - 0 1")
    move = next(iter(board.legal_moves))
    board.push(move)
    child = board.epd()
    board.pop()
    assert FakeLabeller({board.epd(): -100, child: -900}).loss(board, move) == 0
    assert FakeLabeller({board.epd(): 900, child: 900}).loss(board, move) == probe.LOSS_CAP


def test_discrimination_rejects_a_position_with_too_few_moves():
    """A forced or nearly forced position poses no choice worth measuring."""
    board = chess.Board("7k/5QK1/8/8/8/8/8/8 b - - 0 1")  # mated: no moves at all
    assert not FakeLabeller({}).discriminates(board)


def test_discrimination_reads_the_cached_verdict():
    """The screen is cached like any other engine answer, so no engine is needed."""
    board = chess.Board()
    labeller = FakeLabeller({})
    labeller.cache[board.epd() + f" mpv{labeller.depth}"] = 1
    assert labeller.discriminates(board)
    labeller.cache[board.epd() + f" mpv{labeller.depth}"] = 0
    assert not labeller.discriminates(board)


@pytest.mark.parametrize("fen", [
    "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "8/5pk1/6p1/7p/7P/5PP1/6K1/3R4 w - - 0 40",
])
def test_every_position_lands_in_at_least_one_class(fen):
    assert probe.classify(chess.Board(fen))
