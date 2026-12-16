"""Position suites with full history, source-game splits, and multiple tags."""

from __future__ import annotations

import json
from pathlib import Path
import random
from typing import Literal

import chess
import chess.pgn
from pydantic import Field, model_validator

from ..scoring.probe import classify
from .policy import Strict
from .records import digest, file_hash, write_json


class Position(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    source_game: str
    initial_fen: str = chess.STARTING_FEN
    moves: list[str] = Field(default_factory=list, max_length=1024)
    tags: list[str] = Field(default_factory=list)

    def board(self) -> chess.Board:
        board = chess.Board(self.initial_fen)
        if not board.is_valid():
            raise ValueError(f"invalid initial board in {self.id}")
        for uci in self.moves:
            board.push_uci(uci)
        return board

    @model_validator(mode="after")
    def valid(self):
        self.board()
        return self


class Suite(Strict):
    format_version: Literal[1] = 1
    split: Literal["development", "test", "challenge"]
    source_kind: Literal["human", "synthetic", "legacy"]
    provenance: dict = Field(default_factory=dict)
    positions: list[Position] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self):
        if len({p.id for p in self.positions}) != len(self.positions):
            raise ValueError("duplicate position IDs")
        keys = [digest({"fen": p.initial_fen, "moves": p.moves}) for p in self.positions]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate positions with the same history; merge tags instead")
        if any(p.board().is_game_over(claim_draw=True) for p in self.positions):
            raise ValueError("suites must contain nonterminal decisions")
        return self


def load_suite(path: Path) -> Suite:
    return Suite.model_validate_json(Path(path).read_text())


def check_splits(first: Suite, second: Suite):
    games = {p.source_game for p in first.positions} & {p.source_game for p in second.positions}
    positions = {p.board().epd() for p in first.positions} & {p.board().epd() for p in second.positions}
    if games or positions:
        raise ValueError(f"splits overlap: {len(games)} source games, {len(positions)} board positions")


def import_pgn(path: Path, out: Path, *, seed=0, per_game=8, min_ply=12,
               source_kind="human", test_fraction=.25, min_rating=None, max_rating=None,
               min_base_seconds=None, max_games=None) -> dict[str, Suite]:
    if per_game < 1 or min_ply < 0 or not 0 < test_fraction < 1:
        raise ValueError("per_game must be positive and test_fraction between zero and one")
    if min_rating is not None and max_rating is not None and min_rating > max_rating:
        raise ValueError("minimum rating exceeds maximum rating")
    if max_games is not None and max_games < 2:
        raise ValueError("at least two source games are required")
    buckets = {"development": [], "test": []}
    seen_games, seen_positions = set(), set()
    skipped = 0
    with Path(path).open() as stream:
        while (game := chess.pgn.read_game(stream)) is not None:
            if game.errors:
                raise ValueError(f"invalid PGN: {game.errors}")
            if min_rating is not None or max_rating is not None:
                try:
                    ratings = [int(game.headers[k]) for k in ("WhiteElo", "BlackElo")]
                except (ValueError, KeyError):
                    skipped += 1
                    continue
                if any((min_rating is not None and r < min_rating) or (max_rating is not None and r > max_rating) for r in ratings):
                    skipped += 1
                    continue
            if min_base_seconds is not None:
                try:
                    base = int(game.headers.get("TimeControl", "?").split("+")[0])
                except ValueError:
                    skipped += 1
                    continue
                if base < min_base_seconds:
                    skipped += 1
                    continue
            moves = list(game.mainline_moves())
            initial = game.board().fen()
            game_id = digest({"initial_fen": initial, "moves": [m.uci() for m in moves]})
            if game_id in seen_games:
                continue
            seen_games.add(game_id)
            split = "test" if int(digest([seed, game_id])[:12], 16) / 16**12 < test_fraction else "development"
            board, candidates, history = game.board(), [], []
            for ply, move in enumerate(moves, 1):
                board.push(move)
                history.append(move.uci())
                if ply >= min_ply and not board.is_game_over(claim_draw=True):
                    candidates.append((board.epd(), Position(
                        id=digest([game_id, ply])[:20], source_game=game_id,
                        initial_fen=initial, moves=list(history), tags=classify(board))))
            random.Random(f"{seed}:{game_id}").shuffle(candidates)
            added = 0
            for epd, position in candidates:
                if added >= per_game:
                    break
                if epd in seen_positions:
                    continue
                seen_positions.add(epd)
                buckets[split].append(position)
                added += 1
            if max_games is not None and len(seen_games) >= max_games:
                break
    if not all(buckets.values()):
        raise ValueError("not enough independent games for both splits; provide more PGN games")
    suites = {split: Suite(split=split, source_kind=source_kind,
                          provenance={"pgn_sha256": file_hash(path), "seed": seed,
                                      "per_game": per_game, "min_ply": min_ply,
                                      "test_fraction": test_fraction,
                                      "filters": {"min_rating": min_rating, "max_rating": max_rating,
                                                  "min_base_seconds": min_base_seconds, "max_games": max_games},
                                      "eligible_games": len(seen_games), "skipped_games": skipped,
                                      "sampling": "uniform within source game; duplicate boards removed",
                                      "source_game_split": True}, positions=positions)
              for split, positions in buckets.items()}
    check_splits(suites["development"], suites["test"])
    for split, suite in suites.items():
        write_json(Path(out) / f"{split}.json", suite.model_dump())
    return suites


def migrate_legacy(path: Path, out: Path, split="development") -> Suite:
    data = json.loads(Path(path).read_text())
    mapping = data.get("positions", data)
    positions = {}
    for tag, fens in mapping.items():
        for fen in fens:
            board = chess.Board(fen)
            key = digest(fen)[:20]
            if key not in positions:
                # One conservative cluster: the original independent games are
                # unknown, so these rows cannot produce a game-clustered CI.
                positions[key] = Position(id=key, source_game="unknown-legacy-corpus", initial_fen=fen)
            if tag not in positions[key].tags:
                positions[key].tags.append(tag)
    suite = Suite(split=split, source_kind="legacy", positions=list(positions.values()),
                  provenance={"source_sha256": file_hash(path), "source_game_split": False,
                              "history": "unavailable; initial FEN only", "status": "exploratory only"})
    write_json(out, suite.model_dump())
    return suite
