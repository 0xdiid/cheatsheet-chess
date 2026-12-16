"""chessbench CLI.

Commands:
  generate     run a benchmark session against an LLM, save session JSON
  validate     structural check + jargon lint on a constitution or session JSON
  build        compile a constitution into a bot workspace via the builder agent
  evaluate     play an existing bot workspace against the ladder
  score        full sandboxed pipeline: session/constitution -> build -> evaluate -> report
  compare      run generate+score for several models, appending to the leaderboard
  leaderboard  show recorded scores by model

`score` and `compare` take -n to repeat the whole pass and report the mean and
spread; completed trials are reused unless --force wipes the run directory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .config import load_config
from .leaderboard import SORT_KEYS
from .schema import Constitution, GameRecord, SessionResult
from .validation import lint


def _load_constitution(path: Path) -> tuple[Constitution | None, bool, SessionResult | None]:
    """Accepts either a bare constitution JSON or a session JSON.

    Returns (constitution, parsed_ok, session). parsed_ok is False when a
    session recorded a parse failure (the bot is then pure random); session is
    None for bare constitution files.
    """
    data = json.loads(path.read_text())
    if "constitution" in data and "mode" in data:
        session = SessionResult.model_validate(data)
        return session.constitution, session.constitution is not None, session
    return Constitution.model_validate(data), True, None


def cmd_generate(args) -> int:
    from .harness.runner import run_session

    cfg = load_config(args.config)
    session = run_session(args.mode, cfg, model=args.model, cycles=args.cycles)
    out = Path(args.out)
    out.write_text(session.model_dump_json(indent=2))
    if session.constitution is None:
        print(f"session saved to {out}, but no valid constitution was parsed: {session.parse_error}")
        return 1
    c = session.constitution
    print(f"session saved to {out}")
    print(f"constitution: {c.name!r}, {len(c.definitions)} definitions, "
          f"{c.top_level_rule_count()} top-level rules ({c.total_rule_count()} total)")
    return 0


def cmd_validate(args) -> int:
    try:
        constitution, ok, _ = _load_constitution(Path(args.constitution))
    except (ValidationError, json.JSONDecodeError) as e:
        print(f"INVALID: {e}")
        return 1
    if constitution is None or not ok:
        print("INVALID: session contains no parsed constitution")
        return 1
    cfg = load_config(args.config)
    warnings = lint(constitution)
    metrics = constitution.length_metrics()
    print(f"valid: {constitution.name!r}, {len(constitution.definitions)} definitions, "
          f"{constitution.total_rule_count()} rules, {metrics.words} words")
    if cfg.word_budget and metrics.words > cfg.word_budget:
        print(f"  warning: {metrics.words} words exceeds the {cfg.word_budget}-word budget; "
              "repair before evaluation; nothing is trimmed")
    for w in warnings:
        print(f"  warning: {w}")
    if warnings:
        print(f"{len(warnings)} lint warning(s). These rules may be ignored at build time.")
    return 0


def cmd_build(args) -> int:
    from .scoring.builder import BuildError, build_bot

    cfg = load_config(args.config)
    constitution, ok, _ = _load_constitution(Path(args.constitution))
    if constitution is None or not ok:
        print("no parsed constitution in input; nothing to build", file=sys.stderr)
        return 1
    workspace = Path(args.workspace)
    try:
        report = build_bot(constitution, workspace, cfg)
    except BuildError as e:
        print(f"build failed: {e}", file=sys.stderr)
        return 1
    print(f"bot built in {workspace}")
    if report:
        print(f"implemented {len(report.implemented)} rules, ignored {len(report.ignored)}")
        for ig in report.ignored:
            print(f"  ignored: {ig.rule!r} ({ig.reason})")
    else:
        print("warning: builder produced no readable build_report.json")
    return 0


def _labeller(cfg, depth):
    from .scoring.probe import Labeller
    return Labeller(engine_path=cfg.stockfish_path, depth=depth,
                    cache_path=Path(".chessbench_labels.json"))


def cmd_suite(args) -> int:
    from .scoring.probe import build_suite, measure_baseline, save_suite

    cfg = load_config(args.config)
    def progress(phase, **kw):
        if phase == "corpus":
            total = sum(kw["counts"].values())
            print(f"corpus: {total} classified positions from play")
        else:
            print(f"  {kw['name']:22s} kept {kw['kept']:3d} of {kw['pool']} candidates")

    exclude = None
    if args.exclude:
        from .scoring.probe import suite_positions, load_suite
        positions, _ = load_suite(Path(args.exclude))
        exclude = suite_positions(positions)
        print(f"excluding {len(exclude)} positions already in {args.exclude}")

    with _labeller(cfg, args.depth) as labeller:
        suite = build_suite(cfg, labeller, per_class=args.per_class,
                            seed=args.seed, max_positions=args.max_positions,
                            games_per_pair=args.games_per_pair,
                            exclude=exclude, progress=progress)
    for name, fens in sorted(suite.items()):
        print(f"  {name:22s} {len(fens):3d} positions")
    total = sum(len(v) for v in suite.values())

    print("measuring the floor (what guessing scores on this suite)...")
    with _labeller(cfg, args.depth) as labeller:
        baseline = measure_baseline(suite, labeller, cfg)
    save_suite(Path(args.out), suite, baseline)
    print(f"{total} positions, floor {baseline * 100:.0f}% -> {args.out}")
    return 0


def cmd_probe(args) -> int:
    from .scoring.probe import load_suite, probe_bot
    from .scoring.score import chessbench_score

    cfg = load_config(args.config)
    workspace = Path(args.workspace)
    constitution_path = (Path(args.constitution) if getattr(args, "constitution", None)
                         else workspace / "constitution.json")
    if not (workspace / "bot.py").exists():
        print(f"no bot.py in {workspace}", file=sys.stderr)
        return 1
    suite_path = Path(args.suite)
    if not suite_path.exists():
        print(f"no suite at {suite_path}; run 'chessbench suite' first", file=sys.stderr)
        return 1
    suite, meta = load_suite(suite_path)
    baseline = meta.get("baseline_accuracy")

    with _labeller(cfg, args.depth) as labeller:
        result = probe_bot(workspace, suite, labeller, cfg,
                           effort_budget=args.effort_budget)
    print(result.summary())

    words = None
    if constitution_path.exists():
        try:
            words = _load_constitution(constitution_path)[0].length_metrics().words
        except Exception:
            words = None
    headline = None
    if baseline is not None and words:
        headline = chessbench_score(result.accuracy, words, baseline)
        print(f"\nchessbench score: {headline}  ({words} words, "
              f"{result.accuracy * 100:.0f}% found, floor {baseline * 100:.0f}%)")
    elif baseline is None:
        print("\n(suite has no measured floor; rebuild it to get a score)")
    out = Path(args.out) if args.out else workspace / "probe_report.json"
    out.write_text(json.dumps({
        "per_class": result.per_class, "positions": result.positions,
        "forfeits": result.forfeits, "mean_loss": result.mean_loss,
        "worst_class": result.worst_class, "worst_loss": result.worst_loss,
        "worst_accuracy": result.worst_accuracy,
        "accuracy": result.accuracy, "median_loss": result.median_loss,
        "score": headline, "words": words, "baseline_accuracy": baseline,
        "effort_budget": args.effort_budget if args.effort_budget is not None else cfg.effort_budget,
    }, indent=2))
    print(f"full report: {out}")

    if args.leaderboard:
        from .leaderboard import attach_probe, load_entries
        path = Path(args.leaderboard)
        entries = load_entries(path)
        target = str(workspace)
        matches = [e for e in entries if e.workdir and target.startswith(e.workdir)]
        if not matches:
            print(f"no leaderboard row for {target}; probe not recorded", file=sys.stderr)
        else:
            attach_probe(matches[-1], json.loads(out.read_text()))
            path.write_text(json.dumps([e.model_dump() for e in entries], indent=2))
            print(f"recorded on {matches[-1].model} ({matches[-1].timestamp[:10]})")
    return 0


def cmd_evaluate(args) -> int:
    from .scoring.referee import evaluate_bot
    from .scoring.score import compile_report
    from .scoring.builder import load_build_report

    cfg = load_config(args.config)
    workspace = Path(args.workspace)
    if not (workspace / "bot.py").exists():
        print(f"no bot.py in {workspace}", file=sys.stderr)
        return 1

    constitution = None
    constitution_path = Path(args.constitution) if args.constitution else workspace / "constitution.json"
    if constitution_path.exists():
        try:
            constitution, _, _ = _load_constitution(constitution_path)
        except (ValidationError, json.JSONDecodeError) as e:
            print(f"warning: could not parse {constitution_path}: {e}", file=sys.stderr)
    else:
        print("warning: no constitution.json found; length metrics and composite score omitted",
              file=sys.stderr)

    def progress(g: GameRecord):
        print(f"  vs {g.opponent} as {g.bot_color}: {g.result} ({g.termination}, {g.plies} plies)")

    effort_out: dict = {}
    games = evaluate_bot(
        workspace, cfg, seed=args.seed,
        skip_missing_engines=args.skip_missing_engines, progress=progress,
        eval_budget=args.eval_budget, effort_budget=args.effort_budget,
        effort_out=effort_out,
    )
    report = compile_report(games, load_build_report(workspace), constitution=constitution)
    report.eval_budget = args.eval_budget if args.eval_budget is not None else cfg.eval_budget
    report.effort_budget = args.effort_budget if args.effort_budget is not None else cfg.effort_budget
    report.effort = effort_out or None
    out = Path(args.out) if args.out else workspace / "eval_report.json"
    out.write_text(report.model_dump_json(indent=2))
    _print_report(report, out)
    return 0


def cmd_score(args) -> int:
    from .leaderboard import append_entry, entry_from_aggregate
    from .pipeline import run_trials, score_constitution

    cfg = load_config(args.config)
    workdir = Path(args.workdir)
    constitution, parsed, session = _load_constitution(Path(args.session))

    def trial(trial_dir: Path, seed: int):
        report = score_constitution(
            constitution, parsed, trial_dir, cfg, seed=seed,
            skip_missing_engines=args.skip_missing_engines, progress=_progress,
        )
        _print_report(report, trial_dir / "report.json")
        return report

    aggregate = run_trials(
        args.trials, workdir, trial, seed=args.seed, force=args.force,
    )
    _print_aggregate(aggregate, workdir / "aggregate.json")
    if aggregate.trials == 0:
        print("no trial produced a report", file=sys.stderr)
        return 1

    if args.leaderboard:
        entry = entry_from_aggregate(
            aggregate,
            model=session.model if session else "manual",
            mode=session.mode if session else "manual",
            cycles=session.cycles if session else 1,
            seed=args.seed, cfg=cfg, workdir=workdir,
        )
        append_entry(Path(args.leaderboard), entry)
        print(f"recorded in {args.leaderboard}")
    return 0


def cmd_compare(args) -> int:
    from .harness.runner import run_session
    from .leaderboard import (
        append_entry, entry_from_aggregate, error_entry, load_entries, render_table,
    )
    from .pipeline import run_trials, score_constitution

    cfg = load_config(args.config)
    runs_dir = Path(args.runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    lb_path = runs_dir / "leaderboard.json"

    for model in args.models:
        slug = model.replace("/", "-").replace(":", "-")
        workdir = runs_dir / f"{slug}--{args.mode}"
        print(f"\n=== {model} ({args.mode}), {args.trials} trial(s) ===")
        sessions = []

        def trial(trial_dir: Path, seed: int, model=model, sessions=sessions):
            # Each trial re-samples the model: a fresh session, a fresh build,
            # and a fresh set of games. That spread is the point of -n.
            session = run_session(args.mode, cfg, model=model, cycles=args.cycles)
            sessions.append(session)
            trial_dir.mkdir(parents=True, exist_ok=True)
            (trial_dir / "session.json").write_text(session.model_dump_json(indent=2))
            if session.constitution is None:
                print(f"no valid constitution produced: {session.parse_error}", file=sys.stderr)
            report = score_constitution(
                session.constitution, session.constitution is not None, trial_dir, cfg,
                seed=seed, skip_missing_engines=args.skip_missing_engines,
                progress=_progress,
            )
            _print_report(report, trial_dir / "report.json")
            return report

        aggregate = run_trials(
            args.trials, workdir, trial, seed=args.seed, force=args.force,
        )
        _print_aggregate(aggregate, workdir / "aggregate.json")
        cycles = sessions[-1].cycles if sessions else (args.cycles or 1)
        if aggregate.trials == 0:
            append_entry(lb_path, error_entry(
                model, args.mode, cycles, args.seed, cfg, "; ".join(aggregate.errors),
            ))
            continue
        append_entry(lb_path, entry_from_aggregate(
            aggregate, model=model, mode=args.mode, cycles=cycles,
            seed=args.seed, cfg=cfg, workdir=workdir,
        ))

    print()
    print(render_table(load_entries(lb_path), sort_key=args.sort))
    return 0


def cmd_leaderboard(args) -> int:
    from .leaderboard import load_entries, render_table

    lb_path = Path(args.runs_dir) / "leaderboard.json"
    print(render_table(load_entries(lb_path), sort_key=args.sort))
    return 0


def _progress(g: GameRecord) -> None:
    print(f"  vs {g.opponent} as {g.bot_color}: {g.result} ({g.termination}, {g.plies} plies)")


def _print_report(report, out: Path) -> None:
    print()
    print(f"rating: {report.rating}" + (f"  ({report.rating_note})" if report.rating_note else ""))
    print(f"quality score: {report.quality_score}/100")
    if report.length is not None:
        ln = report.length
        print(f"length: {ln.definitions} definitions, {ln.rules_top_level} rules "
              f"+ {ln.conditions} conditions ({ln.rules_total} total), "
              f"{ln.words} words, {ln.chars} chars")
        print(f"efficiency: {report.efficiency} rating points above baseline per 100 words")
        print(f"composite score: {report.composite_score}")
    if report.rules_dropped_over_budget or report.definitions_dropped_over_budget:
        print(f"over word budget: dropped {report.rules_dropped_over_budget} rule(s), "
              f"{report.definitions_dropped_over_budget} definition(s) before build")
    fb = report.fallbacks
    print(f"bot moves: {report.bot_moves}, random fallbacks: {fb.total()} "
          f"(no_rule={fb.no_rule}, illegal={fb.illegal}, error={fb.error}, timeout={fb.timeout})")
    print(f"deductions: {report.score_components}")
    print(f"full report: {out}")


def _print_aggregate(aggregate, out: Path) -> None:
    print()
    n = aggregate.trials
    if n == 0:
        print(f"no completed trials ({aggregate.failed_trials} failed)")
        for err in aggregate.errors:
            print(f"  {err}")
        return
    label = "trial" if n == 1 else "trials"
    print(f"=== mean of {n} {label} ===")
    for name in ("rating", "quality_score", "composite_score", "efficiency", "words"):
        stat = getattr(aggregate, name)
        if not stat.n:
            continue
        spread = f" +/- {stat.stdev}" if stat.n > 1 else ""
        rng = f"  [{stat.min:g}, {stat.max:g}]" if stat.n > 1 else ""
        print(f"{name}: {stat.mean}{spread}{rng}")
    print(f"fallback rate: {aggregate.fallback_rate.mean * 100:.0f}%")
    if aggregate.rating_note:
        print(f"note: {aggregate.rating_note}")
    if aggregate.failed_trials:
        print(f"{aggregate.failed_trials} trial(s) failed:")
        for err in aggregate.errors:
            print(f"  {err}")
    print(f"aggregate: {out}")


def legacy_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chessbench", description=__doc__)
    parser.add_argument("--config", type=Path, default=None, help="path to chessbench.toml")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("generate", help="run a benchmark session against an LLM")
    p.add_argument("--mode", choices=["single", "tools", "recursive", "recursive-tools"], default="single")
    p.add_argument("--model", default=None, help="openrouter model id (default from config)")
    p.add_argument("--cycles", type=int, default=None, help="cycles for the recursive modes")
    p.add_argument("--out", default="session.json")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("validate", help="validate + lint a constitution or session JSON")
    p.add_argument("constitution")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("build", help="compile a constitution into a bot workspace")
    p.add_argument("constitution")
    p.add_argument("--workspace", default="bot_workspace")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("evaluate", help="evaluate an existing bot workspace")
    p.add_argument("workspace")
    p.add_argument("--constitution", default=None,
                   help="constitution JSON for length metrics (default: <workspace>/constitution.json)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--out", default=None)
    p.add_argument("--skip-missing-engines", action="store_true",
                   help="skip stockfish opponents if the binary is missing")
    p.add_argument("--eval-budget", type=int, default=None, metavar="N",
                   help="cap the bot at N visited positions per move (default: config)")
    p.add_argument("--effort-budget", type=int, default=None, metavar="N",
                   help="cap the bot at N steps of by-hand work per move (default: config)")
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser("suite", help="build the probe suite of positions (writes JSON)")
    p.add_argument("--out", default="suite.json")
    p.add_argument("--per-class", type=int, default=12)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--depth", type=int, default=12, help="stockfish depth for labels")
    p.add_argument("--exclude", default=None, metavar="SUITE",
                   help="an existing suite whose positions this one must not reuse")
    p.add_argument("--max-positions", type=int, default=1500,
                   help="how many candidate positions to screen before giving up")
    p.add_argument("--games-per-pair", type=int, default=6,
                   help="games played per opponent pairing while sampling")
    p.set_defaults(func=cmd_suite)

    p = sub.add_parser("probe", help="where does a bot lose value? centipawn loss by class")
    p.add_argument("workspace")
    p.add_argument("--suite", default="suite.json")
    p.add_argument("--constitution", default=None,
                   help="constitution JSON for the word count (default: <workspace>/constitution.json)")
    p.add_argument("--depth", type=int, default=12)
    p.add_argument("--effort-budget", type=int, default=None, metavar="N")
    p.add_argument("--out", default=None)
    p.add_argument("--leaderboard", default=None, metavar="FILE",
                   help="also record the verdict on the newest row for this workdir")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("score", help="full pipeline: constitution/session -> build -> evaluate")
    p.add_argument("session", help="session JSON or bare constitution JSON")
    p.add_argument("--workdir", default="run")
    p.add_argument("-n", "--trials", type=int, default=1,
                   help="repeat the build+evaluate pass n times and average (seed increments per trial)")
    p.add_argument("--force", action="store_true",
                   help="wipe the workdir first instead of reusing completed trials")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--skip-missing-engines", action="store_true")
    p.add_argument("--leaderboard", default="runs/leaderboard.json",
                   help="leaderboard file to append to ('' to skip recording)")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("compare", help="benchmark several models and update the leaderboard")
    p.add_argument("--models", nargs="+", required=True, help="openrouter model ids")
    p.add_argument("--mode", choices=["single", "tools", "recursive", "recursive-tools"], default="single")
    p.add_argument("--cycles", type=int, default=None, help="cycles for the recursive modes")
    p.add_argument("--runs-dir", default="runs")
    p.add_argument("-n", "--trials", type=int, default=1,
                   help="independent trials per model (fresh session each) to average over")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--force", action="store_true",
                   help="wipe each model's run dir first instead of reusing completed trials")
    p.add_argument("--sort", choices=list(SORT_KEYS), default="score")
    p.add_argument("--skip-missing-engines", action="store_true")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("leaderboard", help="show recorded scores by model")
    p.add_argument("--runs-dir", default="runs")
    p.add_argument("--sort", choices=list(SORT_KEYS), default="score")
    p.set_defaults(func=cmd_leaderboard)

    args = parser.parse_args(argv)
    return args.func(args)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--legacy" in argv:
        import os
        previous_image = os.environ.get("CHESSBENCH_LEGACY_IMAGE")
        argv.remove("--legacy")
        if any(command in argv for command in ("build", "generate", "score", "compare")):
            print("The legacy shell-agent author/compiler is retired. Use the default v1 authoring and scoring commands; archived v0 artifacts remain inspectable.", file=sys.stderr)
            return 1
        if any(command in argv for command in ("evaluate", "probe")):
            if "--legacy-image" not in argv:
                print("Legacy generated code requires --legacy-image sha256:<local Docker image ID>. See docs/v1/usage.md; v1 needs no container.", file=sys.stderr)
                return 1
            index = argv.index("--legacy-image")
            if index + 1 >= len(argv):
                return 1
            os.environ["CHESSBENCH_LEGACY_IMAGE"] = argv[index + 1]
            del argv[index:index + 2]
        print("Legacy exploratory track: results are not comparable with v1 and do not measure human usability.", file=sys.stderr)
        try:
            return legacy_main(argv)
        finally:
            if previous_image is None:
                os.environ.pop("CHESSBENCH_LEGACY_IMAGE", None)
            else:
                os.environ["CHESSBENCH_LEGACY_IMAGE"] = previous_image
    if "--v1.2" in argv:
        argv.remove("--v1.2")
        from .v1.cli import main as v1_main
        return v1_main(argv)
    from .v13.cli import main as v13_main
    return v13_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
