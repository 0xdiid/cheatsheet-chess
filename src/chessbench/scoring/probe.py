"""Probing: how much does a constitution lose, and where?

The ladder answers one question -- how strong is this thing -- with a single
number over a homogeneous pile of positions, and a single number is best served
by a single general-purpose scoring rule. That is why every entry so far is one
scoring function and one rule, and why the format's ordered, conditional rules
go unused.

Probing asks a different question: in which *kinds* of position does the
constitution give away value? A position is labelled once by Stockfish, the bot
plays it under the same effort budget it plays games under, and the difference
between the two evaluations is the loss. Losses are reported per class, and the
headline is the class it handles worst.

Two forces then point the same way. Scoring on the worst class means breadth
beats depth: being excellent at material and blind in pawn endgames scores as
blind in pawn endgames. And under an effort budget, breadth is only affordable
through specialisation, because a rule that fires only in pawn endgames costs
nothing anywhere else while a monolithic evaluation pays its full price on every
move. Together they make a series of narrow rules the cheap way to score well,
which is the shape of knowledge a person could actually use.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import chess
import chess.engine

from ..config import Config
from .referee import BotProcess, make_opponent

# Centipawns, to match the engine's units. The referee's own table is in pawns
# and is used for opponent play, not for measurement.
CENTIPAWNS = {
    chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
    chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0,
}

# A move that forfeits (budget blown, crash, no rule) is scored as this much
# loss, and every real loss is clamped to it, so a bot cannot dodge a hard
# position more cheaply than it can play it badly.
LOSS_CAP = 1000

# Keep a position only when the choice actually matters: the gap between the
# best move and the median legal move must be at least this many centipawns.
# Positions where everything is fine teach nothing and reward nothing.
DISCRIMINATION = 80

# How deep into the move list the gap is measured: the best move must beat the
# fifth-best by DISCRIMINATION, so a position with five equally good moves is
# discarded as teaching nothing.
DISCRIMINATION_LINES = 5


# --- classes ----------------------------------------------------------------
# Predicates, not editorial judgement: each is a computable property of the
# position, so the suite can be rebuilt from a seed and audited.


def _material(board: chess.Board, color: bool) -> int:
    return sum(CENTIPAWNS[pt] * len(board.pieces(pt, color))
               for pt in CENTIPAWNS)


def _piece_types_on(board: chess.Board) -> set[int]:
    return {p.piece_type for p in board.piece_map().values()}


def in_check(board: chess.Board) -> bool:
    return board.is_check()


def hanging_piece(board: chess.Board) -> bool:
    """An enemy piece stands undefended on a square the mover attacks."""
    them = not board.turn
    for square, piece in board.piece_map().items():
        if piece.color != them or piece.piece_type == chess.KING:
            continue
        if board.is_attacked_by(board.turn, square) and not board.is_attacked_by(them, square):
            return True
    return False

def opening(board: chess.Board) -> bool:
    return board.fullmove_number <= 10 and len(board.piece_map()) >= 26


def middlegame(board: chess.Board) -> bool:
    return chess.QUEEN in _piece_types_on(board) and 12 <= len(board.piece_map()) < 26


def pawn_endgame(board: chess.Board) -> bool:
    return _piece_types_on(board) <= {chess.PAWN, chess.KING}


def rook_endgame(board: chess.Board) -> bool:
    types = _piece_types_on(board)
    return chess.ROOK in types and types <= {chess.ROOK, chess.PAWN, chess.KING}


def promotion_near(board: chess.Board) -> bool:
    for square, piece in board.piece_map().items():
        if piece.piece_type != chess.PAWN:
            continue
        rank = chess.square_rank(square)
        if (piece.color == chess.WHITE and rank >= 5) or (piece.color == chess.BLACK and rank <= 2):
            return True
    return False


def winning_conversion(board: chess.Board) -> bool:
    """Clearly ahead: the class where knowing what to do next is the whole game."""
    edge = _material(board, board.turn) - _material(board, not board.turn)
    return edge >= 300 and len(board.piece_map()) <= 16


CLASSES: dict[str, Callable[[chess.Board], bool]] = {
    "in check": in_check,
    "hanging piece": hanging_piece,
    "opening": opening,
    "middlegame": middlegame,
    "pawn endgame": pawn_endgame,
    "rook endgame": rook_endgame,
    "promotion near": promotion_near,
    "winning conversion": winning_conversion,
}


def classify(board: chess.Board) -> list[str]:
    """Every class the position belongs to; a position can teach more than one thing."""
    return [name for name, predicate in CLASSES.items() if predicate(board)]


# --- labelling --------------------------------------------------------------


@dataclass
class Labeller:
    """Stockfish evaluations, cached on disk by FEN so a suite is labelled once."""

    engine_path: str
    depth: int = 12
    cache_path: Optional[Path] = None
    cache: dict[str, int] = field(default_factory=dict)
    _engine: Optional[chess.engine.SimpleEngine] = None

    def __enter__(self):
        self._engine = chess.engine.SimpleEngine.popen_uci(self.engine_path)
        from ..v1.records import digest, file_hash
        import shutil
        self._cache_spec = {"protocol": "legacy-raw-cp-v2", "engine": self._engine.id,
                            "binary_sha256": file_hash(Path(shutil.which(self.engine_path) or self.engine_path)),
                            "depth": self.depth}
        if self.cache_path and self.cache_path.exists():
            data = json.loads(self.cache_path.read_text())
            if data.get("spec") != self._cache_spec:
                self._engine.quit()
                self._engine = None
                raise ValueError("legacy label cache is incompatible; use a new probe_cache path (old labels preserved)")
            self.cache = data["values"]
        return self

    def __exit__(self, *exc):
        if self._engine is not None:
            self._engine.quit()
        self.save()
        return False

    def save(self) -> None:
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps({"spec": self._cache_spec, "values": self.cache}, indent=0, sort_keys=True))

    def evaluate(self, board: chess.Board) -> int:
        """Centipawns for the side to move. Terminal positions score themselves."""
        key = board.fen() + " " + " ".join(m.uci() for m in board.move_stack) + f" d{self.depth}"
        if key in self.cache:
            return self.cache[key]
        if board.is_checkmate():
            value = -100000
        elif board.is_game_over():
            value = 0
        else:
            assert self._engine is not None
            info = self._engine.analyse(board, chess.engine.Limit(depth=self.depth))
            value = info["score"].pov(board.turn).score(mate_score=100000)
        value = int(value)
        self.cache[key] = value
        return value

    def loss(self, board: chess.Board, move: chess.Move) -> int:
        """How much the move gave away, against the best the position offered.

        The position's own evaluation already is the best line's, so the loss is
        that plus the evaluation of what the opponent now has.
        """
        best = self.evaluate(board)
        board.push(move)
        try:
            theirs = self.evaluate(board)
        finally:
            board.pop()
        return max(0, min(LOSS_CAP, best + theirs))

    def discriminates(self, board: chess.Board) -> bool:
        """True when the choice matters: a merely reasonable move is clearly worse.

        One multi-PV call rather than a walk over every legal move -- the screen
        runs over thousands of candidate positions, so it has to cost one engine
        call, not thirty.
        """
        if board.legal_moves.count() < 4:
            return False
        key = board.epd() + f" mpv{self.depth}"
        if key in self.cache:
            return bool(self.cache[key])
        assert self._engine is not None
        lines = self._engine.analyse(board, chess.engine.Limit(depth=self.depth),
                                     multipv=DISCRIMINATION_LINES)
        scores = [line["score"].pov(board.turn).score(mate_score=LOSS_CAP)
                  for line in lines]
        spread = scores[0] - scores[-1] if len(scores) > 1 else 0
        verdict = len(scores) >= 2 and spread >= DISCRIMINATION
        self.cache[key] = int(verdict)
        return verdict


# --- suite ------------------------------------------------------------------


def build_suite(cfg: Config, labeller: Labeller, per_class: int = 12,
                seed: int = 0, max_positions: int = 1500,
                games_per_pair: int = 6,
                exclude: Optional[set[str]] = None,
                progress=None) -> dict[str, list[str]]:
    """Sample positions from ladder games, keep the ones that pose a real choice.

    Two phases, and the split matters. First a corpus is played out and every
    position filed under the classes it belongs to, with no engine involved.
    Only then is each class sampled *uniformly at random* and screened.

    Taking the first n positions a game happens to produce instead would make
    the suite depend on traversal order: classes that fill early would be
    stocked entirely with opening-ish positions, and growing the suite would
    change what it measures rather than how precisely it measures it. Sampling
    from the corpus keeps per_class a precision knob, so a bigger suite is the
    same instrument with a steadier hand.
    """
    rng = random.Random(seed)
    seen: set[str] = set(exclude or ())
    corpus: dict[str, list[str]] = {name: [] for name in CLASSES}

    pairs = [(a, b) for a in cfg.opponents for b in cfg.opponents if a.name < b.name]
    rng.shuffle(pairs)
    for first, second in pairs:
        white = make_opponent(first, cfg.stockfish_path)
        black = make_opponent(second, cfg.stockfish_path)
        try:
            for _ in range(games_per_pair):
                board = chess.Board()
                while not board.is_game_over() and board.ply() < cfg.max_plies:
                    mover = white if board.turn == chess.WHITE else black
                    board.push(mover.pick(board, rng))
                    if board.is_game_over() or board.epd() in seen:
                        continue
                    seen.add(board.epd())
                    for name in classify(board):
                        corpus[name].append(board.fen())
        finally:
            white.close()
            black.close()

    if progress:
        progress(phase="corpus", counts={k: len(v) for k, v in corpus.items()})

    suite: dict[str, list[str]] = {}
    screened = 0
    for name, fens in corpus.items():
        rng.shuffle(fens)
        kept: list[str] = []
        for fen in fens:
            if len(kept) >= per_class or screened >= max_positions:
                break
            screened += 1
            if labeller.discriminates(chess.Board(fen)):
                kept.append(fen)
        suite[name] = kept
        if progress:
            progress(phase="screen", name=name, kept=len(kept), pool=len(fens))
    return suite


# --- the floor -------------------------------------------------------------

# The empty constitution: no rules, so every move is the referee's random legal
# one. Seeded from the position so the floor is the same number every time it
# is measured.
RANDOM_MOVER = '''"""The empty constitution: every move is a random legal move."""
import random

import chess


def choose_move(fen):
    board = chess.Board(fen)
    moves = list(board.legal_moves)
    return random.Random(board.epd()).choice(moves).uci() if moves else None
'''

SUITE_VERSION = 1


def measure_baseline(positions: dict[str, list[str]], labeller: "Labeller",
                     cfg: Config) -> float:
    """What guessing scores on this suite: the zero point of the aptitude scale.

    Measured once, when the suite is built, and stored with it. Recomputing it
    per run would let the scale drift under everyone's feet.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        (workspace / "bot.py").write_text(RANDOM_MOVER)
        result = probe_bot(workspace, positions, labeller, cfg, effort_budget=0)
    return result.accuracy


def load_suite(path: Path) -> tuple[dict[str, list[str]], dict]:
    """Returns (positions, metadata). Accepts a bare class->fens mapping too."""
    data = json.loads(Path(path).read_text())
    if "positions" in data and isinstance(data["positions"], dict):
        meta = {k: v for k, v in data.items() if k != "positions"}
        return data["positions"], meta
    return data, {}


def save_suite(path: Path, positions: dict[str, list[str]], baseline: float) -> None:
    Path(path).write_text(json.dumps({
        "version": SUITE_VERSION,
        "baseline_accuracy": round(baseline, 4),
        "classes": {k: len(v) for k, v in positions.items()},
        "positions": positions,
    }, indent=1))


# --- probing ----------------------------------------------------------------


# A move within this much of the engine's best counts as found rather than missed.
FOUND_WITHIN = 20


@dataclass
class ProbeResult:
    """Accuracy leads, loss follows.

    Per-position loss is heavy-tailed and capped, so a class mean is carried by
    a handful of disasters and moves by 100cp between a 25- and a 50-position
    sample of the same constitution. The share of moves found within
    FOUND_WITHIN centipawns of best is a proportion, steady to a few points at
    the same sizes, so accuracy is the headline and loss is reported beside it
    as colour. Median loss is kept for the same reason: it survives the tail.
    """

    per_class: dict[str, dict] = field(default_factory=dict)
    positions: int = 0
    forfeits: int = 0
    mean_loss: float = 0.0
    median_loss: float = 0.0
    worst_class: str = ""
    worst_accuracy: float = 0.0
    worst_loss: float = 0.0
    accuracy: float = 0.0

    def summary(self) -> str:
        rows = [f"{'class':22s} {'n':>3s} {'found':>6s} {'median':>7s} {'mean':>6s}"]
        for name, data in sorted(self.per_class.items(), key=lambda kv: kv[1]["accuracy"]):
            rows.append(f"{name:22s} {data['n']:3d} {data['accuracy'] * 100:5.0f}% "
                        f"{data['median']:7.0f} {data['acpl']:6.0f}")
        rows.append("")
        rows.append(f"worst class: {self.worst_class}, best move found "
                    f"{self.worst_accuracy * 100:.0f}% of the time")
        rows.append(f"overall: {self.accuracy * 100:.0f}% found, median {self.median_loss:.0f} cp, "
                    f"mean {self.mean_loss:.0f} cp, {self.forfeits} forfeited")
        return "\n".join(rows)


def probe_bot(workspace: Path, suite: dict[str, list[str]], labeller: Labeller,
              cfg: Config, effort_budget: Optional[int] = None,
              progress=None) -> ProbeResult:
    """Play every suite position once, under the same budget games are played under."""
    budget = effort_budget if effort_budget is not None else cfg.effort_budget
    result = ProbeResult()
    all_losses: list[int] = []
    hits = 0
    with BotProcess(Path(workspace), move_timeout=cfg.move_timeout,
                    effort_budget=budget) as bot:
        for name, fens in suite.items():
            losses: list[int] = []
            class_hits = 0
            for fen in fens:
                board = chess.Board(fen)
                uci, reason = bot.choose(fen)
                move = None
                if uci:
                    try:
                        candidate = chess.Move.from_uci(uci)
                        if candidate in board.legal_moves:
                            move = candidate
                    except ValueError:
                        move = None
                if move is None:
                    result.forfeits += 1
                    loss = LOSS_CAP
                else:
                    loss = labeller.loss(board, move)
                losses.append(loss)
                if loss <= FOUND_WITHIN:
                    class_hits += 1
                if progress:
                    progress(cls=name, fen=fen, loss=loss, reason=reason)
            if not losses:
                continue
            result.per_class[name] = {
                "n": len(losses),
                "acpl": sum(losses) / len(losses),
                "median": sorted(losses)[len(losses) // 2],
                "accuracy": class_hits / len(losses),
            }
            all_losses += losses
            hits += class_hits
    if all_losses:
        result.positions = len(all_losses)
        result.mean_loss = sum(all_losses) / len(all_losses)
        result.median_loss = sorted(all_losses)[len(all_losses) // 2]
        result.accuracy = hits / len(all_losses)
        # Worst by accuracy, the statistic that holds still between sample sizes.
        worst = min(result.per_class.items(), key=lambda kv: kv[1]["accuracy"])
        result.worst_class = worst[0]
        result.worst_accuracy = worst[1]["accuracy"]
        result.worst_loss = worst[1]["acpl"]
    return result


def suite_positions(suite: dict[str, list[str]]) -> set[str]:
    """Every position in a suite, as EPDs, for excluding from another split."""
    return {chess.Board(fen).epd() for fens in suite.values() for fen in fens}
