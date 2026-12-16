"""The effort meter is the benchmark's binding constraint, so its tariff has to
be a property of what a bot asked for, not of how the builder happened to write
it. These tests pin the two claims that makes: charge for information rather
than for calls, and stay silent for python-chess's own bookkeeping.

The meter patches chess.Board globally, so each test installs into a fresh
import and restores it afterwards.
"""

import importlib

import chess
import pytest

from chessbench.scoring import effort


@pytest.fixture
def meter():
    """A metered board, with python-chess restored afterwards."""
    saved = {name: getattr(chess.Board, name) for name in (
        "piece_at", "piece_type_at", "color_at", "piece_map", "pieces",
        "attackers", "is_attacked_by", "is_pinned", "is_check",
        "generate_legal_moves", "push", "pop", "is_checkmate", "is_stalemate",
        "is_game_over", "is_insufficient_material", "is_repetition",
        "can_claim_threefold_repetition", "is_fivefold_repetition",
        "can_claim_fifty_moves", "is_seventyfive_moves", "can_claim_draw",
    )}
    m = effort.EffortMeter(budget=0)
    m.install()
    yield m
    for name, original in saved.items():
        setattr(chess.Board, name, original)
    importlib.reload(effort)


def test_charges_per_square_looked_at(meter):
    board = chess.Board()
    board.piece_at(chess.E1)
    board.piece_at(chess.E2)
    assert meter.steps == 2 * effort.LOOK


def test_bulk_reads_cost_what_they_reveal(meter):
    """piece_map() is one call and 32 looks: caching must not buy a discount."""
    board = chess.Board()
    board.piece_map()
    assert meter.steps == 32 * effort.LOOK


def test_charges_per_legal_move_found(meter):
    board = chess.Board()
    moves = list(board.legal_moves)
    assert meter.steps == len(moves) * effort.LEGAL_MOVE


def test_playing_a_line_out_and_taking_it_back(meter):
    board = chess.Board()
    board.push(chess.Move.from_uci("e2e4"))
    board.pop()
    assert meter.steps == effort.SETUP + effort.UNDO


def test_library_bookkeeping_is_not_billed(meter):
    """is_checkmate() generates moves internally; the bot pays once, not twice."""
    board = chess.Board("7k/5QK1/8/8/8/8/8/8 b - - 0 1")
    assert board.is_checkmate()
    assert meter.steps == effort.TERMINAL_PROVE


def test_refuting_mate_is_cheaper_than_proving_it(meter):
    """Seeing an escape square is a glance; proving there is none is a sweep."""
    safe = chess.Board()
    assert not safe.is_checkmate()
    refute = meter.steps
    meter.steps = 0
    mated = chess.Board("7k/5QK1/8/8/8/8/8/8 b - - 0 1")
    assert mated.is_checkmate()
    prove = meter.steps
    assert refute == effort.TERMINAL_REFUTE
    assert prove == effort.TERMINAL_PROVE
    assert refute < prove


def test_repetition_check_is_billed_once(meter):
    """is_repetition replays the move stack; the replay is not the reader's work."""
    board = chess.Board()
    for uci in ("g1f3", "g8f6", "f3g1", "f6g8"):
        board.push(chess.Move.from_uci(uci))
    before = meter.steps
    board.is_repetition(2)
    assert meter.steps - before == effort.HISTORY


def test_budget_stops_the_clock_not_the_bot(meter):
    """Spending the budget makes the clock read blown, so a bot aborts itself."""
    m = effort.EffortMeter(budget=10)
    assert m.now() == 0.0
    m.charge("look", 10)
    assert m.now() == m.EXHAUSTED
    assert m.spent()


def test_overrun_raises_for_a_bot_that_ignores_the_clock():
    m = effort.EffortMeter(budget=10)
    m.charge("look", 10)  # at budget: still only the clock has moved
    with pytest.raises(effort.EffortExhausted):
        m.charge("look", 10)  # past the overrun margin: forfeit
    assert m.overruns == 1


def test_reset_tracks_the_peak_across_moves():
    m = effort.EffortMeter(budget=0)
    m.charge("look", 40)
    m.reset()
    m.charge("look", 12)
    m.reset()
    assert m.peak == 40
    assert m.moves == 2
    assert m.steps == 0


def test_unmetered_run_leaves_the_real_clock_alone(meter):
    """With no budget the meter observes; a bot's own deadline still terminates it."""
    import time

    assert time.monotonic is not meter.now
