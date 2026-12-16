"""Canonical human instructions rendered directly from executable semantics."""

from .policy import Expr, Policy


def expression(e: Expr, terms: dict[str, str] | None = None) -> str:
    terms = terms or {}
    a = [expression(x, terms) for x in e.args]
    op = e.op
    if op in ("number", "bool", "square", "piece", "color"):
        return {True: "yes", False: "no"}[e.value] if op == "bool" else str(e.value)
    if op == "var":
        return e.name
    if op == "call":
        return f"{terms.get(e.name, e.name)}({', '.join(a)})"
    binary = {"add": "+", "sub": "−", "mul": "×", "eq": "equals", "lt": "<", "le": "≤", "and": "and", "or": "or"}
    if op in binary:
        return f"({a[0]} {binary[op]} {a[1]})"
    if op == "if":
        return f"[if {a[0]}, use {a[1]}; otherwise use {a[2]}]"
    if op == "lookup":
        return f"[value of {a[0]} using " + ", ".join(f"{k}={e.values[k]}" for k in sorted(e.values)) + "]"
    if op in ("min", "max", "abs"):
        return f"{ {'min': 'smaller', 'max': 'larger', 'abs': 'absolute value'}[op]}({', '.join(a)})"
    if op == "not":
        return f"not ({a[0]})"
    if op in ("any_square", "sum_squares"):
        return f"[{'there is a square' if op == 'any_square' else 'sum over squares'} {e.name}, scanning a1–h1, a2–h2, through a8–h8: {a[0]}]"
    if op == "any_move":
        return f"[among the first {e.limit} legal moves in the stated order, there is a move {e.name} for which {a[0]}]"
    if op == "after":
        return f"[imagine {a[0]}; evaluate {a[1]} in that position; then restore]"
    templates = {
        "from": "source square of {0}", "to": "destination square of {0}",
        "promotion": "promotion piece of {0} (none if absent)",
        "piece_at": "piece on {0} (none if empty)", "ours": "{0} contains my piece",
        "theirs": "{0} contains an opponent piece", "rank": "rank of {0}, counted from {1}'s side",
        "file": "file number of {0} (a=1 through h=8)",
        "attacked": "{0} is attacked by {1}", "attacks": "the piece on {0} attacks {1}",
        "capture": "{0} is a capture", "captured": "piece captured by {0} (including en passant; none if absent)",
        "castles": "{0} is castling", "check": "the side to move is in check",
        "mate": "the side to move is checkmated", "stalemate": "the side to move is stalemated",
        "repetitions": "number of occurrences of this position in the game, including now",
        "move_occurrences": "number of occurrences of {0} among my preceding {1} turns",
    }
    return templates[op].format(*a)


def stopping_protocol(settings) -> str:
    game = (f"{settings.game_effort_budget} units per game, shared across your turns"
            if settings.game_effort_budget is not None else "no cumulative game-work cap")
    tariff = "; ".join(f"{k}={settings.costs[k]}" for k in sorted(settings.costs))
    return (f"Allowance: {settings.effort_budget} work units per turn; {game}; at most {settings.max_memory} live memory slots. "
            "Stop before an unaffordable operation or memory allocation. Reserve imagine and restore together. "
            f"Tariff: {tariff}. Each evaluated expression costs logic, plus its operation cost. "
            "Constants, variables, branches, and boolean short-circuiting add no other cost. "
            "Each generated legal move costs legal_move and one memory slot; each inspected square costs inspection. "
            "Order each piece's discoveries by reverse-order insertion; charge comparison per insertion test. "
            "Each accepted candidate, bound loop, and definition parameter costs one memory slot. "
            "Release rule memory on advancing rules; release loop/parameter memory on return; retain the fallback. "
            "Square/move-loop visits cost inspection; sums cost arithmetic per addition. "
            "Preferences and shortlist insertion tests cost comparison. Capture facts cost inspection+legal_move. "
            "History costs history plus inspection for every recorded ply. The initial terminal check costs terminal. "
            "Arithmetic/rank/file, comparisons/not, lookups/calls, attacks, board inspections, and terminal predicates "
            "use their named tariffs. Move facts retain their discovery position through imagined continuations; "
            "board queries use the current position. Only imagine a move in its discovery position. "
            "The facilitator tracks this experimental accounting during execution pilots. Record counting difficulties; "
            "these costs are not calibrated to human time. "
            f"Automated safeguards: {settings.move_timeout:g} seconds per decision, {settings.max_plies} plies per game; "
            "a game reaching the ply limit is unfinished unless the board is already terminal.")


def render(policy: Policy, settings=None) -> str:
    if settings is None:
        from .config import Settings
        settings = Settings()
    terms = {d.id: d.term for d in policy.definitions}
    lines = [f"# {policy.name}", "",
             "Use this guide on your turn. ‘Me’ means you throughout an imagined line; the side to move changes after each imagined move.", "",
             "Discover moves piece by piece: inspect source squares a1, a2, …, h8. For each piece of the side to move, list its legal moves matching the requested source (all moves, captures, or a named piece type). Order that piece's destinations in the same square order, then promotions bishop, knight, queen, rook. Finish listing the inspected piece before stopping at the requested candidate limit. Discovery, storage, and ordering count as work, including discoveries beyond that limit. Repeat discovery when a new rule requests it. Attacks include pinned pieces; attack is not the same as a legal capture.", "",
             "Evaluate numbered rules in order. Move to the next rule only if its condition fails or it has no qualifying candidate. Check paired conditions left to right, stopping when their answer is known. Every square loop visits at most 64 squares; an ‘exists’ check stops at its first witness.", ""]
    if policy.definitions:
        lines += ["## Definitions", ""]
        for d in policy.definitions:
            params = ", ".join(f"{p.name}: {p.type}" for p in d.parameters)
            lines += [f"**{d.term} ({params})**: {expression(d.body, terms)}.", ""]
    lines += ["## Rules", ""]
    for i, r in enumerate(policy.rules, 1):
        source = "legal moves" if r.source == "legal" else "legal captures" if r.source == "captures" else f"legal {r.source} moves"
        lines += [f"{i}. **{r.name}** ({r.id}). When {expression(r.when, terms)}, discover up to {r.scan_limit} {source}. Keep a move only if {expression(r.where, terms)}.", ""]
        if r.select == "first":
            lines += ["   Play the first qualifying candidate without checking the remaining candidates.", ""]
            continue
        if r.shortlist:
            lines += [f"   Score every qualifying move by {expression(r.shortlist.by, terms)}. Keep the {r.shortlist.size} highest, preserving move order for ties.", ""]
        lines += [f"   Prefer the move with the highest value of {expression(r.prefer, terms)}. Equally preferred moves are all permitted; the bot takes the first in the stated order.", ""]
    fallback = "the first legal move discovered at the start of the turn" if policy.fallback == "first_legal" else "no move (the procedure fails)"
    lines += ["## Stopping", "", f"If no rule supplies a move, use {fallback}.", ""]
    if policy.on_budget == "best_completed":
        lines += [f"When work runs out, use the best fully scored candidate of the current rule, if one exists; otherwise use {fallback}. Preliminary shortlist scores are not completed final scores.", ""]
    else:
        lines += [f"When work runs out, use {fallback}.", ""]
    lines += ["If the fallback is first-legal, discover and retain it before evaluating any rule. If that discovery cannot be afforded, no fallback is available. Never begin an action you cannot finish within the remaining allowance. Square/piece observations, arithmetic, comparisons, glossary lookups, memory, and imagined moves all count. The current allowance is an experimental work measure; it has not been calibrated to human minutes.", ""]
    lines += [stopping_protocol(settings), ""]
    return "\n".join(lines)


def complexity(policy: Policy, settings=None) -> dict:
    def walk(e):
        return [e] + [node for a in e.args for node in walk(a)]
    roots = [d.body for d in policy.definitions]
    for r in policy.rules:
        roots += [r.when, r.where, r.prefer]
        if r.shortlist:
            roots.append(r.shortlist.by)
    nodes = [n for r in roots for n in walk(r)]
    return {"guide_words": len(render(policy, settings).split()), "definitions": len(policy.definitions),
            "rules": len(policy.rules), "expression_nodes": len(nodes),
            "concept_references": sum(n.op == "call" for n in nodes),
            "bounded_loops": sum(n.op in ("any_move", "any_square", "sum_squares") for n in nodes),
            "human_validation": "not_measured"}
