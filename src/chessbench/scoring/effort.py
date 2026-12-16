"""Effort metering: what would a human pay to follow these rules by hand?

chessbench's question is whether a model can compress chess judgement into a
procedure a person could actually run. That only means something if the bench
prices the procedure. This module charges a bot for the work its rules demand
per move, in *steps* -- one step is roughly one deliberate act at the board.

Two design rules make the count mean something:

Charge for information, not for calls. A bot that reads all 32 pieces with one
piece_map() is charged 32, the same as one that calls piece_at 32 times. What a
human pays for is looking, so caching in the generated Python must not make a
constitution look cheaper than it is. This is what keeps the number a property
of the constitution rather than of the builder's coding style.

Charge only the bot's own acts. python-chess calls itself constantly --
is_checkmate() generates moves, is_repetition() replays the stack -- and those
are the library's bookkeeping, not the reader's. Every hook checks the calling
module and stays silent for library-internal traffic, so a bot is billed once
for what it asked for, at the public-API level.

The tariff below is deliberately coarse. Its job is to rank constitutions
against each other on a human scale, not to model a particular person.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

# --- tariff -----------------------------------------------------------------
# Steps charged per act. Coarse on purpose: order-of-magnitude honesty beats
# false precision.

LOOK = 1  # inspect one square, or read one piece off the board
SCAN_LINE = 6  # trace the lines into a square (who attacks it?)
SETUP = 10  # play a candidate move out on the board, ready to judge it
UNDO = 2  # take it back
LEGAL_MOVE = 2  # find and verify one legal move
# Mate and stalemate are cheap to refute and expensive to prove, which is how a
# person actually pays for them: you see an escape square and move on, or you go
# piece by piece to establish there is none. A flat rate charges the rare case
# every time and prices "don't get mated" out of a human budget.
TERMINAL_REFUTE = 8  # find one legal move and you know it is neither
TERMINAL_PROVE = 36  # no move exists: check every piece to be sure
COUNT_MATERIAL = 8  # sweep the board for what is left on it
HISTORY = 15  # check the game record for a repetition or the 50-move count

# A bot that never checks a clock cannot be stopped by moving one, so the meter
# also enforces a hard stop. Well-behaved constitutions abort at the budget and
# never reach it; one that ignores deadlines overruns and forfeits the move,
# which is the honest verdict on rules a person could not have finished.
OVERRUN = 1.5


class EffortExhausted(BaseException):
    """Raised when a bot blows past its budget without ever checking the clock.

    Deliberately not an Exception: generated bots wrap choose_move in a bare
    ``except Exception`` and would otherwise swallow the forfeit and report "no
    rule applies", which is the wrong verdict and one that varies with the
    builder's error handling. Only the host catches this.
    """


@dataclass
class EffortMeter:
    """Counts steps and, once the budget is gone, tells the bot its clock ran out.

    The budget is spent through the bot's own deadline check: the patched clock
    reads normal until the budget is exhausted and then jumps past any plausible
    limit, so the constitution takes the abort path it already defines and
    returns its best move so far. No exception crosses bot code, so a bot that
    runs out of budget degrades the way it would on a real timeout instead of
    scoring an error.
    """

    budget: int
    steps: int = 0
    peak: int = 0
    moves: int = 0
    overruns: int = 0
    breakdown: dict[str, int] = field(default_factory=dict)
    _installed: bool = False

    EXHAUSTED = 1e9

    def charge(self, kind: str, amount: int) -> None:
        self.steps += amount
        self.breakdown[kind] = self.breakdown.get(kind, 0) + amount
        if self.budget and self.steps > self.budget * OVERRUN:
            self.overruns += 1
            raise EffortExhausted(
                f"{self.steps} steps spent of a {self.budget} budget"
            )

    def reset(self) -> None:
        if self.steps > self.peak:
            self.peak = self.steps
        if self.steps:
            self.moves += 1
        self.steps = 0

    def now(self) -> float:
        return self.EXHAUSTED if (self.budget and self.steps >= self.budget) else 0.0

    def spent(self) -> bool:
        return bool(self.budget) and self.steps >= self.budget

    # -- instrumentation ----------------------------------------------------

    def install(self) -> None:
        """Patch chess.Board and the clock. Idempotent; call before importing the bot."""
        if self._installed:
            return
        self._installed = True

        import chess

        meter = self
        getframe = sys._getframe

        def external(depth: int = 2) -> bool:
            """True when the immediate caller is bot code rather than python-chess."""
            mod = getframe(depth).f_globals.get("__name__", "")
            return mod != "chess" and not mod.startswith("chess.")

        def bill(name: str, kind: str, cost, unwrapped=None):
            """Wrap Board.<name>, charging `cost` (int, or a callable on the result)."""
            original = getattr(chess.Board, name)

            def wrapper(self, *args, **kwargs):
                result = original(self, *args, **kwargs)
                if external():
                    amount = cost(result) if callable(cost) else cost
                    if amount:
                        meter.charge(kind, amount)
                return result

            wrapper.__name__ = name
            setattr(chess.Board, name, wrapper)

        # Reading the board.
        for name in ("piece_at", "piece_type_at", "color_at"):
            bill(name, "look", LOOK)
        bill("piece_map", "look", lambda r: max(1, len(r)))
        bill("pieces", "look", lambda r: max(1, len(r)))
        bill("attackers", "scan", lambda r: SCAN_LINE + len(r))
        for name in ("is_attacked_by", "is_pinned", "is_check"):
            bill(name, "scan", SCAN_LINE)

        # Finding moves. Charged per move actually produced, so a bot that only
        # peeks at the first few captures pays less than one that lists them all.
        #
        # board.legal_moves reaches the generator through LegalMoveGenerator, so
        # the immediate caller is python-chess either way. Billing the iteration
        # protocol -- and only that -- separates "the bot asked for the moves"
        # from "is_checkmate() is generating them to prove a mate", which is
        # already charged at TERMINAL.
        entry_points = {"__iter__", "__len__", "__bool__", "__contains__", "count"}
        original_generate = chess.Board.generate_legal_moves

        def generate_legal_moves(self, *args, **kwargs):
            caller = getframe(1)
            mod = caller.f_globals.get("__name__", "")
            library = mod == "chess" or mod.startswith("chess.")
            billable = not library or caller.f_code.co_name in entry_points
            for move in original_generate(self, *args, **kwargs):
                if billable:
                    meter.charge("moves", LEGAL_MOVE)
                yield move

        chess.Board.generate_legal_moves = generate_legal_moves

        # Playing a line out and taking it back.
        bill("push", "setup", SETUP)
        bill("pop", "setup", UNDO)

        # Verdicts. Priced by which way the answer went: refuting costs a
        # glance, proving costs a sweep.
        terminal_cost = lambda over: TERMINAL_PROVE if over else TERMINAL_REFUTE  # noqa: E731
        for name in ("is_checkmate", "is_stalemate", "is_game_over"):
            bill(name, "terminal", terminal_cost)
        bill("is_insufficient_material", "terminal", COUNT_MATERIAL)
        for name in ("is_repetition", "can_claim_threefold_repetition",
                     "is_fivefold_repetition", "can_claim_fifty_moves",
                     "is_seventyfive_moves", "can_claim_draw"):
            bill(name, "history", HISTORY)

        self._patch_clock()

    def _patch_clock(self) -> None:
        """Only with a budget to enforce: with none, the meter observes and the bot
        keeps its real clock, so an unmetered run still terminates."""
        if not self.budget:
            return
        import time

        time.monotonic = self.now
        time.time = self.now
        time.perf_counter = self.now

    def report(self) -> dict:
        return {
            "budget": self.budget,
            "moves_metered": self.moves,
            "peak_steps_per_move": self.peak,
            "overruns": self.overruns,
            "breakdown": dict(sorted(self.breakdown.items(), key=lambda kv: -kv[1])),
        }


class PositionMeter(EffortMeter):
    """The narrower cap: count positions the bot visits, ignore what it does there.

    Kept because it answers a different question -- how far ahead may it look,
    holding evaluation cost free -- which is the right control when comparing
    two constitutions that search differently but evaluate alike.
    """

    def install(self) -> None:
        if self._installed:
            return
        self._installed = True

        import chess

        meter = self
        getframe = sys._getframe
        original_push = chess.Board.push

        def counting_push(board, move):
            mod = getframe(1).f_globals.get("__name__", "")
            if mod != "chess" and not mod.startswith("chess."):
                meter.charge("positions", 1)
            return original_push(board, move)

        chess.Board.push = counting_push
        self._patch_clock()
