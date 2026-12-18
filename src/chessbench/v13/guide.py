"""Three faithful views: playing card, learning guide, and execution contract."""

from pathlib import Path

import chess
import chess.svg

from .config import DEFAULTS
from .records import write_json
from .runtime import COSTS
from .vocabulary import CATALOG

EXAMPLES = [
    {"id": "fork", "concepts": ["fork", "safe", "fork_value"], "fen": "3k3q/8/7N/8/8/8/8/1K6 w - - 0 1", "move": "h6f7",
     "explanation": "Nf7+ attacks the king and queen. The fork pattern is present; neither can capture the knight immediately."},
    {"id": "unsafe-fork", "concepts": ["fork", "safe", "allows_capture"], "fen": "3k1r1q/8/7N/8/8/8/8/1K6 w - - 0 1", "move": "h6f7",
     "explanation": "Nf7+ is still a fork, but ...Rxf7 captures the knight. Recognizing a fork is not the same as winning material."},
    {"id": "pin", "concepts": ["pin"], "fen": "4k3/4n3/8/8/8/8/8/R5K1 w - - 0 1", "move": "a1e1",
     "explanation": "Re1 pins the knight to its king. Moving the knight off the e-file would expose check."},
    {"id": "development", "concepts": ["development", "centralization"], "fen": chess.STARTING_FEN, "move": "g1f3",
     "explanation": "Nf3 develops a knight from its original square and brings it closer to the centre. Na3 also develops it, with less centralization."},
    {"id": "stalemate", "concepts": ["gives_stalemate", "gives_mate"], "fen": "7k/8/5KQ1/8/8/8/8/8 w - - 0 1", "move": "g6f7",
     "explanation": "Qf7 leaves the opposing king without a legal move but does not give check: stalemate, not checkmate."},
]


def terms(policy):
    return {**{k: v["title"] for k, v in CATALOG.items()}, **{d.id: d.name for d in policy.definitions}}


def condition(c, names):
    if c is None: return "always"
    if c.all: return "(" + "; and ".join(condition(x, names) for x in c.all) + ")"
    if c.any: return "(" + "; or ".join(condition(x, names) for x in c.any) + ")"
    title = names[c.concept]
    if c.comparison == "true": return title
    if c.comparison == "false": return f"not {title}"
    comparison = {"at_least": "at least", "at_most": "at most", "equal": "equal to"}[c.comparison]
    return f"{title} {comparison} {c.value}"


def preferences(items, names):
    if not items: return "use source-square then destination-square order"
    phrases = {"capture": "captures", "promotion": "promotions", "castle": "castling", "gives_check": "giving check",
               "gives_mate": "checkmate", "gives_stalemate": "stalemate", "allows_capture": "allowing capture of the moved piece",
               "safe": "immediate safety", "attacked": "an attacked destination", "defended": "a defended destination",
               "hanging": "a hanging piece", "fork": "a fork", "pin": "an absolute pin", "recapture": "recaptures",
               "development": "minor-piece development", "outpost": "a pawn-supported outpost", "repeats": "repeating a position",
               "in_check": "check against the side to move", "endgame": "a sparse ending", "ahead": "a material advantage"}
    rendered = []
    for preference in items:
        name, high = preference.concept, preference.direction == "higher"
        if name in CATALOG and CATALOG[name]["type"] == "number":
            rendered.append(f"{'higher' if high else 'lower'} {names[name].lower()}")
        else:
            phrase = phrases.get(name, f"moves satisfying {names[name]}")
            rendered.append(phrase if high else "avoiding " + phrase)
    return "; then ".join(rendered)


def candidates(spec, names):
    source = {"legal": "all legal moves", "checks": "checks", "captures": "captures", "forcing": "checks, captures and promotions",
              "quiet": "moves that neither capture nor check", "king": "king moves", "development": "minor-piece development moves"}[spec.source]
    return f"Consider {source}" + (f" satisfying {condition(spec.where, names)}" if spec.where else "")


def playing_card(policy, settings=DEFAULTS):
    names = terms(policy)
    lines = [f"# {policy.name}", "", "Follow the rules in order. The first rule with a qualifying move decides. "
             "Within a preference list, use the next preference only to break a tie. "
             "Recognize candidates across the whole board before limiting a calculation's shortlist. "
             "In candidate filters and preferences, position concepts describe the board after that candidate move; "
             "rule triggers describe the current board.", ""]
    if policy.definitions:
        lines += ["Your additional concepts:", ""]
        for d in policy.definitions:
            lines += [f"- **{d.name}:** {condition(d.condition, names)}."]
        lines += [""]
    for i, rule in enumerate(policy.rules, 1):
        trigger = f"If {condition(rule.when, names).lower()}, " if rule.when else ""
        consider = candidates(rule.candidates, names)
        lines += [f"{i}. **{rule.name}.** {trigger}{consider.lower() if trigger else consider}."]
        if rule.choose == "first":
            lines += ["   Take the first qualifying move in the published square order."]
        elif rule.choose == "rank":
            lines += [f"   Prefer {preferences(rule.candidates.order, names)}."]
        else:
            calc = next(c for c in policy.calculations if c.id == rule.calculation)
            lines += [f"   Order by {preferences(rule.candidates.order, names)}. Apply **{calc.name}** to the first {calc.width} candidates."]
        lines += [""]
    for c in policy.calculations:
        extensions = ", ".join(c.extend_on) or "none"
        lines += [f"**{c.name}:** Start by comparing two plies (your move and their reply), then deepen the entire comparison to {c.depth} plies. "
                  f"At your later turns, {candidates(c.candidates, names).lower()}, ordered by {preferences(c.candidates.order, names)}; keep {c.width}. "
                  f"For the opponent, {candidates(c.replies, names).lower()}, ordered from their perspective by {preferences(c.replies.order, names)}; keep {c.reply_width}. "
                  f"In check, admit all legal evasions before shortlisting. After completing the ordinary depth, try another comparison extending lines after {extensions}, up to {c.max_depth} plies. "
                  f"Limit the entire calculation to {c.positions} visited line positions, including repeated visits while deepening.", "",
                  f"Compare resulting positions from your perspective: {preferences(c.evaluate, names)}. "
                  "Assume the opponent chooses your worst result among the examined replies. A forced win outranks ordinary evaluations and a forced loss ranks below them. "
                  "A draw has zero positional values and loses an otherwise exact tie to a nonterminal position. "
                  "If a deeper comparison is interrupted, retain the last fully completed comparison of all shortlisted candidates; if none finished, retain their original order. "
                  "Unexamined responses remain unknown; this calculation does not prove a move safe.", ""]
    lines += ["**Ties and stopping:** You may choose any equally preferred final move. The reference bot chooses the first by source square, destination square, then promotion letter. "
              "If work runs out during recognition/ranking, retain the best fully examined qualifying move so far. "
              "If no rule supplies one, use the first legal move in square order. "
              "During a calculation, use its completed-comparison rule above. The facilitator tracks the experimental limits in execution.md; they are not human time estimates.", ""]
    return "\n".join(lines)


def used_concepts(policy):
    names = set()
    def visit(value):
        if isinstance(value, dict):
            if value.get("concept") in CATALOG: names.add(value["concept"])
            for v in value.values(): visit(v)
        elif isinstance(value, list):
            for v in value: visit(v)
    visit(policy.model_dump())
    return sorted(names)


def learning_guide(policy):
    lines = [f"# Learning {policy.name}", "", "Use a fixed 60-minute familiarization session: 20 minutes reading, 20 minutes worked positions, "
             "then 20 minutes applying the playing card. Later sessions measure practice and transfer separately. "
             "This is a proposed training protocol, not evidence that sixty minutes is sufficient.", "",
             "Read the recognition procedure before using a concept as a shortcut. All numerical material comparisons use pawn 1, knight/bishop 3, rook 5, queen 9. "
             "A ply is one move by one side. Checks, captures, and promotions are candidate cues, not guarantees of good play.", ""]
    for name in used_concepts(policy):
        item = CATALOG[name]
        lines += [f"**{item['title']}** (`{name}`): {item['procedure']}" + (f" {item['caution']}" if item["caution"] else ""), ""]
    lines += ["Worked examples and counterexamples:", ""]
    for example in EXAMPLES:
        lines += [f"![{example['id']} before the move](boards/{example['id']}.svg)", "", example["explanation"], ""]
    lines += ["Practice: explain why the unsafe fork fails; find a legal alternative; distinguish checkmate from stalemate; "
              "then apply every rule to an unfamiliar position. Record concept errors, missed candidates, unfinished lines, lookups, and time. "
              "Repeat on new positions after practice and again after a delay. Human outcomes must be observed, not filled from the interpreter.", ""]
    return "\n".join(lines)


def execution_spec(settings=DEFAULTS):
    return ("# Execution contract 1.6\n\n"
            "No model or chess engine chooses moves for the submitted procedure. Shared concepts use the published recognition steps. "
            "Candidate discovery enumerates the whole legal set, ordered by UCI source/destination/promotion letters, before filtering and ranking. "
            "First-match rules stop at their first qualifying candidate; rank/calculation rules inspect every candidate until a limit stops them. "
            "There is no arbitrary first-40-moves prefix. Custom definitions combine shared concepts; priorities are lexicographic, not weighted sums.\n\n"
            "Observations and imagined child positions are cached only within a decision and position/perspective. Reusing an observation costs a lookup. "
            "A new position costs an imagine and a reserved restore; game history is retained. Material accounting and recognition work remain metered. "
            "Calculation position limits count searched nodes, while the global imagination limit also counts hypothetical positions used to recognize concepts. "
            "Recognition branches can therefore exceed a calculation's reported line depth. An incomplete deeper pass never replaces a completed shallower comparison.\n\n"
            f"Per decision: {settings.work_per_move} work units; {settings.imagined_positions} imagined positions; "
            f"{settings.move_timeout:g} real seconds as a software safeguard. No cumulative game-work cap. "
            f"Games stop after {settings.max_plies} plies; unfinished games score zero in the headline score and retain optimistic bounds. "
            "The referee draws actual third repetitions or elapsed fifty-move claims, never a merely possible future repetition. "
            "A runtime failure or timeout forfeits; an intentional bounded stop may return a legal move.\n\n"
            f"Tariff: {', '.join(f'{k}={v}' for k, v in COSTS.items())}. These are provisional operation counts, not calibrated human seconds. "
            "Players use the playing card and learning guide; facilitators handle accounting. Classical target: 90 minutes plus 30 seconds per move, "
            "with first-use and practiced performance reported separately. This target is not simulated by the work budget.\n")


def check_limits(policy, size, settings=DEFAULTS):
    if size["guide_words"] > settings.guide_words:
        raise ValueError(f"playing card has {size['guide_words']} words, limit {settings.guide_words}")
    if len(policy.calculations) > settings.calculations:
        raise ValueError(f"constitution has {len(policy.calculations)} calculations, limit {settings.calculations}")
    for c in policy.calculations:
        if max(c.width, c.reply_width) > settings.calculation_width:
            raise ValueError(f"calculation {c.id} keeps more than {settings.calculation_width} moves per turn")
        if c.positions > settings.calculation_positions:
            raise ValueError(f"calculation {c.id} visits {c.positions} positions, limit {settings.calculation_positions}")


def complexity(policy, settings=DEFAULTS):
    card = playing_card(policy, settings)
    return {"guide_words": len(card.split()), "learning_words": len(learning_guide(policy).split()),
            "shared_concepts": len(used_concepts(policy)), "definitions": len(policy.definitions),
            "rules": len(policy.rules), "calculations": len(policy.calculations),
            "max_depth": max((c.max_depth for c in policy.calculations), default=1),
            "weighted_formulas": 0, "human_validation": "not_measured"}


def build(policy, out: Path, settings=DEFAULTS):
    size = complexity(policy, settings)
    if size["guide_words"] > settings.guide_words:
        raise ValueError(f"playing card has {size['guide_words']} words; maximum {settings.guide_words}; nothing is trimmed")
    out = Path(out); (out / "boards").mkdir(parents=True, exist_ok=True)
    write_json(out / "constitution.json", policy.model_dump())
    for name, text in (("guide.md", playing_card(policy, settings)), ("learning.md", learning_guide(policy)), ("execution.md", execution_spec(settings))):
        (out / name).write_text(text)
    for example in EXAMPLES:
        board, move = chess.Board(example["fen"]), chess.Move.from_uci(example["move"])
        if not board.is_valid() or move not in board.legal_moves:
            raise ValueError(f"invalid vocabulary teaching example: {example['id']}")
        (out / "boards" / f"{example['id']}.svg").write_text(chess.svg.board(board, arrows=[chess.svg.Arrow(move.from_square, move.to_square)], size=360))
    return size
