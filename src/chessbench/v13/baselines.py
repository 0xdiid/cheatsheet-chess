"""Public controls use exactly the vocabulary, rules and limits under test."""

from .policy import Constitution


def yes(name): return {"concept": name}
def no(name): return {"concept": name, "comparison": "false"}
def order(*names):
    return [{"concept": name.lstrip("-"), "direction": "lower" if name.startswith("-") else "higher"} for name in names]


def baseline(name="reference"):
    if name == "first-legal":
        return Constitution.model_validate({"name": "First legal move", "rules": [{"id": "move", "name": "Play the first legal move", "choose": "first"}]})
    safe = {"all": [yes("safe"), no("gives_stalemate"), no("repeats")]}
    rules = [
        {"id": "mate", "name": "Take checkmate", "choose": "first", "candidates": {"source": "checks", "where": yes("gives_mate")}},
        {"id": "capture", "name": "Take safe material", "candidates": {"source": "captures", "where": safe,
            "order": order("capture_value", "-moving_value")}},
        {"id": "ending", "name": "Confine the king and bring support", "when": {"all": [yes("endgame"), yes("ahead")]},
         "candidates": {"where": safe, "order": order("material", "-king_mobility", "king_confinement", "king_proximity")}},
        {"id": "develop", "name": "Castle or develop toward the centre", "candidates": {"where": safe,
            "order": order("promotion_value", "castle", "development", "centralization")}},
        {"id": "fallback", "name": "Preserve material and avoid repetition", "candidates": {"order": order("safe", "-repeats", "capture_value", "centralization")}},
    ]
    if name == "principles":
        return Constitution.model_validate({"name": "Shared principles", "rules": rules})
    if name != "reference": raise ValueError(f"unknown baseline {name!r}")
    calculation = {"id": "verify", "name": "Check the opponent's replies", "width": 3, "reply_width": 2,
        "depth": 3, "max_depth": 5, "positions": 96, "extend_on": ["check", "capture"],
        "candidates": {"order": order("gives_mate", "capture_value", "gives_check", "development")},
        "replies": {"order": order("gives_mate", "capture_value", "gives_check", "development")},
        "evaluate": order("material", "development_balance", "centre", "king_safety")}
    rules.insert(1, {"id": "escape", "name": "Answer check after examining replies", "when": yes("in_check"),
        "choose": "calculate", "calculation": "verify", "candidates": {"order": order("safe", "capture_value", "gives_check")}})
    rules.insert(2, {"id": "tactic", "name": "Verify a fork or forcing capture", "choose": "calculate", "calculation": "verify",
        "candidates": {"where": {"all": [yes("safe"), {"any": [yes("fork"), yes("capture")]}]},
                       "order": order("capture_value", "fork_value", "gives_check")}})
    return Constitution.model_validate({"name": "Classical reference", "calculations": [calculation], "rules": rules})
