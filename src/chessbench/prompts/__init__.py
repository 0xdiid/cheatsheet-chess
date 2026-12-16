"""Prompt templates. Loaded via importlib.resources so they ship with the package."""

from importlib.resources import files

from ..config import Config

_OPPONENT_DESC = {
    "random": "uniformly random legal mover",
    "greedy": "greedy capturer (mate-in-1 if present, else highest-value capture, else random)",
    "stockfish": "Stockfish",
}


def load(name: str) -> str:
    return (files(__package__) / name).read_text(encoding="utf-8")


def format_spec() -> str:
    return load("constitution_format.md")


def vocab() -> str:
    return load("standard_vocab.md")


def _ladder_lines(cfg: Config) -> str:
    lines = []
    for o in cfg.opponents:
        desc = _OPPONENT_DESC.get(o.kind, o.kind)
        if o.kind == "stockfish":
            strength = f"UCI_Elo {o.uci_elo}" if o.uci_elo else f"skill level {o.skill_level}"
            desc = f"{desc} at {strength}"
        lines.append(f"   - {o.name}: {desc}, nominal Elo {o.elo:g}")
    return "\n".join(lines)


def scoring_brief(cfg: Config) -> str:
    """The full scoring economics, rendered from the live config so the numbers
    the model optimizes against are the numbers it will be judged by."""
    if cfg.word_budget > 0:
        budget_clause = (
            f"a hard cap of {cfg.word_budget} words. If you exceed it, "
            "the submission is rejected for repair before evaluation; no rules or definitions are deleted."
        )
    else:
        budget_clause = ("no hard cap is enforced, but the composite divisor "
                         "above still punishes every extra word.")
    if cfg.effort_budget:
        effort_clause = (
            f"a hard cap of {cfg.effort_budget} steps of by-hand work per move, "
            "priced by the table below. This is the constraint the benchmark is "
            "built around; see 'The effort budget'."
        )
        effort_section = "\n\n" + load("bench_effort.md").replace(
            "{EFFORT_BUDGET}", str(cfg.effort_budget)).rstrip()
    else:
        effort_clause = "not metered in this run; only the wall clock below applies."
        effort_section = ""
    return (
        load("bench_scoring.md")
        .replace("{LADDER}", _ladder_lines(cfg))
        .replace("{WORD_BUDGET_CLAUSE}", budget_clause)
        .replace("{EFFORT_BUDGET_CLAUSE}", effort_clause)
        .replace("{MOVE_TIMEOUT}", f"{cfg.move_timeout:g}")
        .rstrip()
        + effort_section
    )


def bench_prompt(mode: str, cfg: Config, note: str = "") -> str:
    """Render the initial bench prompt for a mode ('single', 'tools', 'recursive').

    `note` fills the tools prompt's {NOTE} slot (workspace facts for the
    recursive-tools mode); it is a no-op for prompts without the placeholder.
    """
    name = "bench_tools.md" if mode == "tools" else "bench_single.md"
    return (
        load(name)
        .replace("{SCORING}", scoring_brief(cfg))
        .replace("{FORMAT}", format_spec())
        .replace("{VOCAB}", vocab())
        .replace("{NOTE}", note)
    )


def refine_prompt(previous_json: str, cycle: int, total: int, cfg: Config, stats: str) -> str:
    return (
        load("bench_recursive_refine.md")
        .replace("{SCORING}", scoring_brief(cfg))
        .replace("{FORMAT}", format_spec())
        .replace("{VOCAB}", vocab())
        .replace("{PREVIOUS}", previous_json)
        .replace("{STATS}", stats)
        .replace("{CYCLE}", str(cycle))
        .replace("{TOTAL}", str(total))
    )


def refine_tools_prompt(cycle: int, total: int, cfg: Config, stats: str, note: str = "") -> str:
    return (
        load("bench_recursive_tools_refine.md")
        .replace("{SCORING}", scoring_brief(cfg))
        .replace("{FORMAT}", format_spec())
        .replace("{VOCAB}", vocab())
        .replace("{STATS}", stats)
        .replace("{NOTE}", note)
        .replace("{CYCLE}", str(cycle))
        .replace("{TOTAL}", str(total))
    )


def builder_prompt() -> str:
    return load("builder_prompt.md").replace("{VOCAB}", vocab())
