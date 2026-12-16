"""Small public feedback fixtures, never a held-out strength benchmark."""

from collections import Counter
import chess

from .benchmark import interpreter, make_v1_opponent, play_game, summarise_games
from .config import Opponent, Settings
from .records import seal


def public_protocol():
    # Mechanically constructed positions, not selected from a final test set.
    positions = [
        {"id": "mate_in_one", "fen": "7k/5Q2/6K1/8/8/8/8/8 w - - 0 1"},
        {"id": "rook_endgame", "fen": "7k/8/5K2/8/8/8/8/R7 w - - 0 1"},
        {"id": "promotion", "fen": "7k/P7/6K1/8/8/8/8/8 w - - 0 1"},
        {"id": "check_evasion", "fen": "4k3/8/8/8/8/8/4r3/4K3 w - - 0 1"},
    ]
    scenarios = []
    for opponent in ("random", "greedy"):
        for color in ("white", "black"):
            scenarios.append({"id": f"start-{opponent}-{color}", "kind": "mini_game",
                              "fen": chess.STARTING_FEN, "color": color, "opponent": opponent, "seed": 1729})
    for name, fen in (("queen", "7k/8/5K2/8/8/8/8/Q7 w - - 0 1"),
                      ("rook", "7k/8/5K2/8/8/8/8/R7 w - - 0 1")):
        for color in ("white", "black"):
            scenarios.append({"id": f"convert-{name}-{color}", "kind": "conversion",
                              "fen": fen if color == "white" else chess.Board(fen).mirror().fen(),
                              "color": color, "opponent": "greedy", "seed": 1733})
    return {"version": "public-games-1", "source_kind": "synthetic", "max_plies": 160,
            "positions": positions, "scenarios": scenarios,
            "note": "Public debugging tasks, fixed across trials. No Elo or human usability inference."}


def execution_checks(policy, settings):
    rows = []
    for task in public_protocol()["positions"]:
        board = chess.Board(task["fen"])
        decision = interpreter(policy, settings).decide(board)
        row = {**task, **decision.to_dict()}
        mates = []
        for move in list(board.legal_moves):
            board.push(move)
            if board.is_checkmate():
                mates.append(move.uci())
            board.pop()
        row["mate_in_one_moves"] = mates
        row["missed_mate_in_one"] = bool(mates and decision.move not in mates)
        rows.append(row)
    return rows


def game_feedback(policy, settings: Settings):
    spec = public_protocol()
    cfg = settings.model_copy(update={"max_plies": min(settings.max_plies, spec["max_plies"])})
    games = []
    for task in spec["scenarios"]:
        opponent = make_v1_opponent(Opponent(name=task["opponent"], kind=task["opponent"]))
        try:
            game = play_game(policy, opponent, cfg, color=task["color"] == "white",
                             seed=task["seed"], cluster=task["id"].rsplit("-", 1)[0], initial_fen=task["fen"])
            game.update(opponent=task["opponent"], task=task["id"], kind=task["kind"])
            games.append(game)
        finally:
            opponent.close()
    conversion = [g for g in games if g["kind"] == "conversion"]
    summary = summarise_games(games, policy)
    summary["conversion"] = {"games": len(conversion), "wins": sum(g["result"] == 1 for g in conversion),
                             "terminations": dict(Counter(g["termination"] for g in conversion))}
    summary["procedure_forfeits"] = sum(g["termination"].startswith("policy_") for g in games)
    return seal({"protocol": spec, "settings": cfg.model_dump(), "summary": summary, "games": games})
