"""Referee: plays a compiled bot against the opponent ladder.

The bot runs in its own subprocess (crash/hang isolation). Every bot move
request has four outcomes: a legal move from the ruleset, or a fallback
(no_rule / illegal / error / timeout), in which case the referee plays a
uniformly random legal move and counts it.
"""

from __future__ import annotations

import queue
import random
import shutil
import json
import os
import subprocess
import sys
import threading
import tempfile
import uuid
from importlib.resources import files
from pathlib import Path
from typing import Optional

import chess
import chess.engine

from ..config import Config, OpponentCfg
from ..schema import EvalReport, FallbackCounts, GameRecord

PIECE_VALUES = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0,
}


class _nullcontext:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class BotProcess:
    """Drives a bot workspace over the bot_host line protocol."""

    def __init__(self, workspace: Path, move_timeout: float = 5.0,
                 eval_budget: Optional[int] = None,
                 effort_budget: Optional[int] = None):
        self.workspace = Path(workspace)
        self.move_timeout = move_timeout
        self.eval_budget = eval_budget
        self.effort_budget = effort_budget
        host_src = (files("chessbench.scoring") / "bot_host.py").read_text()
        (self.workspace / "_bot_host.py").write_text(host_src)
        self._proc: Optional[subprocess.Popen] = None
        self._queue: queue.Queue[str] = queue.Queue()
        self._start()

    def _start(self) -> None:
        env = dict(os.environ)
        env.pop("CHESSBENCH_EVAL_BUDGET", None)
        env.pop("CHESSBENCH_EFFORT_BUDGET", None)
        if self.effort_budget:
            env["CHESSBENCH_EFFORT_BUDGET"] = str(self.effort_budget)
        elif self.eval_budget:
            env["CHESSBENCH_EVAL_BUDGET"] = str(self.eval_budget)
        command = [sys.executable, "_bot_host.py"]
        image = os.environ.get("CHESSBENCH_LEGACY_IMAGE")
        self._sandbox_workspace = None
        self._container_name = None
        if image:
            from ..sandbox import legacy_container_command
            self._sandbox_workspace = tempfile.TemporaryDirectory(prefix="chessbench-legacy-")
            isolated = Path(self._sandbox_workspace.name)
            isolated.chmod(0o755)
            # The policy cannot see reports, suites, credentials, or sibling
            # files from its original workspace. Only these inputs are mounted.
            for name in ("bot.py", "_bot_host.py", "constitution.json"):
                if (self.workspace / name).exists():
                    shutil.copyfile(self.workspace / name, isolated / name)
                    (isolated / name).chmod(0o644)
            self._container_name = f"chessbench-{uuid.uuid4().hex}"
            command = legacy_container_command(image, isolated, Path(__file__).resolve().parents[2], env, name=self._container_name)
        self._proc = subprocess.Popen(
            command,
            cwd=self.workspace,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._queue = queue.Queue()
        threading.Thread(target=self._reader, args=(self._proc, self._queue), daemon=True).start()

    def _reader(self, proc: subprocess.Popen, output_queue: queue.Queue) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            output_queue.put(line.rstrip("\n"))

    def _restart(self) -> None:
        self.close()
        self._start()

    def effort_report(self) -> dict:
        """Ask the host for its meter reading. Best effort: a bot that died mid-run
        loses its counts, and an unmetered run reports nothing."""
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return {}
        try:
            with self._lock if hasattr(self, "_lock") else _nullcontext():
                proc.stdin.write("EFFORT\n")
                proc.stdin.flush()
                reply = self._queue.get(timeout=self.move_timeout)
        except Exception:
            return {}
        if not reply.startswith("EFFORT "):
            return {}
        try:
            return json.loads(reply[len("EFFORT "):])
        except json.JSONDecodeError:
            return {}

    def choose(self, fen: str, *, initial_fen: str | None = None,
               moves: list[str] | None = None, game_id: str | None = None) -> tuple[Optional[str], Optional[str]]:
        """Returns (uci_move, fallback_reason). Exactly one is non-None,
        except (None, None) is impossible: no move without reason means 'no_rule'."""
        proc = self._proc
        if proc is None or proc.poll() is not None:
            self._restart()
            proc = self._proc
            if proc is None or proc.poll() is not None:
                return None, "error"
        try:
            assert proc.stdin is not None
            request = {"fen": fen, "initial_fen": initial_fen or fen,
                       "moves": moves or [], "game_id": game_id}
            proc.stdin.write(json.dumps(request) + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, OSError):
            self._restart()
            return None, "error"
        try:
            reply = self._queue.get(timeout=self.move_timeout)
        except queue.Empty:
            self._restart()
            return None, "timeout"
        if reply == "NONE":
            return None, "no_rule"
        if reply == "BUDGET":
            # Ran past the effort budget without ever checking a deadline: the
            # same verdict as running out of clock, because that is what it is.
            return None, "timeout"
        if reply.startswith("ERROR"):
            return None, "error"
        return reply.strip(), None

    def close(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.write("QUIT\n")
                    self._proc.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            self._proc.kill()
            self._proc.wait(timeout=5)
            self._proc = None
        if getattr(self, "_container_name", None):
            subprocess.run(["docker", "rm", "--force", self._container_name], capture_output=True, timeout=10)
            self._container_name = None
        if getattr(self, "_sandbox_workspace", None) is not None:
            self._sandbox_workspace.cleanup()
            self._sandbox_workspace = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Opponent:
    def __init__(self, cfg: OpponentCfg):
        self.cfg = cfg

    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        raise NotImplementedError

    def close(self) -> None:
        pass


class RandomOpponent(Opponent):
    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        return rng.choice(list(board.legal_moves))


class TakerOpponent(Opponent):
    """Takes something if anything is on offer, without caring what. Else random.

    The rung between the random mover and the greedy capturer. Constitutions
    written for a human effort budget land between those two, and without a rung
    there the ladder cannot tell a decent one from a poor one.
    """

    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        captures = [m for m in board.legal_moves if board.is_capture(m)]
        return rng.choice(captures or list(board.legal_moves))


class GreedyOpponent(Opponent):
    """Plays mate-in-1 if present, else the highest-value capture, else random."""

    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        captures = []
        for move in board.legal_moves:
            board.push(move)
            if board.is_checkmate():
                board.pop()
                return move
            board.pop()
            if board.is_capture(move):
                victim = board.piece_at(move.to_square)
                value = PIECE_VALUES[victim.piece_type] if victim else 1  # en passant
                captures.append((value, move))
        if captures:
            best = max(v for v, _ in captures)
            return rng.choice([m for v, m in captures if v == best])
        return rng.choice(list(board.legal_moves))


class ShallowOpponent(Opponent):
    """Two-ply material: takes what it can, and does not leave it hanging.

    The rung between the greedy capturer and Stockfish's 1320 floor. Under a
    human effort budget most constitutions land in that gap, and without it the
    ladder cannot tell them apart.
    """

    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        def material(b: chess.Board, color: bool) -> int:
            total = 0
            for piece_type, value in PIECE_VALUES.items():
                total += value * (len(b.pieces(piece_type, color))
                                  - len(b.pieces(piece_type, not color)))
            return total

        me = board.turn
        best: list[chess.Move] = []
        best_score = None
        for move in board.legal_moves:
            board.push(move)
            if board.is_checkmate():
                board.pop()
                return move
            # the opponent's best reply, by material only
            worst = None
            for reply in board.legal_moves:
                board.push(reply)
                score = material(board, me)
                board.pop()
                if worst is None or score < worst:
                    worst = score
            score = worst if worst is not None else material(board, me)
            board.pop()
            if best_score is None or score > best_score:
                best_score, best = score, [move]
            elif score == best_score:
                best.append(move)
        return rng.choice(best or list(board.legal_moves))


class StockfishOpponent(Opponent):
    def __init__(self, cfg: OpponentCfg, stockfish_path: str):
        super().__init__(cfg)
        self.engine = chess.engine.SimpleEngine.popen_uci(stockfish_path)
        # One thread and a small hash so the same position gives the same move
        # on a loaded machine as on an idle one.
        options: dict = {"Threads": 1, "Hash": 16}
        if cfg.uci_elo is not None:
            options.update({"UCI_LimitStrength": True, "UCI_Elo": max(1320, cfg.uci_elo)})
        elif cfg.skill_level is not None:
            options["Skill Level"] = cfg.skill_level
        self.engine.configure(options)

    def pick(self, board: chess.Board, rng: random.Random) -> chess.Move:
        if self.cfg.depth is not None:
            limit = chess.engine.Limit(depth=self.cfg.depth)
        else:
            limit = chess.engine.Limit(time=self.cfg.movetime or 0.05)
        result = self.engine.play(board, limit)
        assert result.move is not None
        return result.move

    def close(self) -> None:
        self.engine.quit()


def make_opponent(cfg: OpponentCfg, stockfish_path: str) -> Opponent:
    if cfg.kind == "random":
        return RandomOpponent(cfg)
    if cfg.kind == "taker":
        return TakerOpponent(cfg)
    if cfg.kind == "greedy":
        return GreedyOpponent(cfg)
    if cfg.kind == "shallow":
        return ShallowOpponent(cfg)
    if cfg.kind == "stockfish":
        return StockfishOpponent(cfg, stockfish_path)
    raise ValueError(f"unknown opponent kind: {cfg.kind}")


def play_game(
    bot: BotProcess,
    opponent: Opponent,
    bot_color: chess.Color,
    max_plies: int,
    rng: random.Random,
) -> GameRecord:
    board = chess.Board()
    fallbacks = FallbackCounts()
    bot_moves = 0
    moves_uci: list[str] = []
    termination = "ply_cap"

    while len(moves_uci) < max_plies:
        if board.is_game_over(claim_draw=True):
            termination = board.outcome(claim_draw=True).termination.name.lower()
            break
        if board.turn == bot_color:
            bot_moves += 1
            uci, reason = bot.choose(board.fen(), initial_fen=chess.STARTING_FEN,
                                     moves=moves_uci, game_id=str(id(board)))
            move: Optional[chess.Move] = None
            if reason is None and uci is not None:
                try:
                    candidate = chess.Move.from_uci(uci)
                    if candidate in board.legal_moves:
                        move = candidate
                    else:
                        reason = "illegal"
                except ValueError:
                    reason = "illegal"
            if move is None:
                setattr(fallbacks, reason or "no_rule", getattr(fallbacks, reason or "no_rule") + 1)
                move = rng.choice(list(board.legal_moves))
        else:
            move = opponent.pick(board, rng)
        moves_uci.append(move.uci())
        board.push(move)
    else:
        # max_plies reached without game over
        termination = "ply_cap"

    outcome = board.outcome(claim_draw=True)
    if outcome is None:
        result = None
    elif outcome.winner is None:
        result = 0.5
    else:
        result = 1.0 if outcome.winner == bot_color else 0.0

    return GameRecord(
        opponent=opponent.cfg.name,
        opponent_elo=opponent.cfg.elo,
        bot_color="white" if bot_color == chess.WHITE else "black",
        result=result,
        termination=termination,
        plies=len(moves_uci),
        bot_moves=bot_moves,
        fallbacks=fallbacks,
        moves_uci=moves_uci,
    )


def evaluate_bot(
    workspace: Path,
    cfg: Config,
    seed: int = 0,
    skip_missing_engines: bool = False,
    progress=None,
    eval_budget: Optional[int] = None,
    effort_budget: Optional[int] = None,
    effort_out: Optional[dict] = None,
) -> list[GameRecord]:
    """Play the full ladder. Returns raw game records (scoring happens elsewhere)."""
    rng = random.Random(seed)
    opponent_cfgs = list(cfg.opponents)
    if skip_missing_engines and shutil.which(cfg.stockfish_path) is None:
        opponent_cfgs = [o for o in opponent_cfgs if o.kind != "stockfish"]

    games: list[GameRecord] = []
    budget = eval_budget if eval_budget is not None else cfg.eval_budget
    effort = effort_budget if effort_budget is not None else cfg.effort_budget
    with BotProcess(Path(workspace), move_timeout=cfg.move_timeout,
                    eval_budget=budget, effort_budget=effort) as bot:
        for opp_cfg in opponent_cfgs:
            opponent = make_opponent(opp_cfg, cfg.stockfish_path)
            try:
                for i in range(cfg.games_per_opponent):
                    bot_color = chess.WHITE if i % 2 == 0 else chess.BLACK
                    record = play_game(bot, opponent, bot_color, cfg.max_plies, rng)
                    games.append(record)
                    if progress:
                        progress(record)
            finally:
                opponent.close()
        if effort_out is not None:
            effort_out.update(bot.effort_report())
    return games


def aggregate_fallbacks(games: list[GameRecord]) -> tuple[int, FallbackCounts]:
    total_moves = sum(g.bot_moves for g in games)
    agg = FallbackCounts()
    for g in games:
        agg.no_rule += g.fallbacks.no_rule
        agg.illegal += g.fallbacks.illegal
        agg.error += g.fallbacks.error
        agg.timeout += g.fallbacks.timeout
    return total_moves, agg
