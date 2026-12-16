"""Shared scoring pipeline: constitution -> built bot -> ladder games -> report.

`score_constitution` runs one trial; `run_trials` repeats a trial n times into
workdir/trial-NN and averages the reports. Both `chessbench score` and
`chessbench compare` go through here.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from .config import Config
from .schema import AggregateReport, Constitution, EvalReport
from .scoring.aggregate import aggregate_reports
from .scoring.builder import BuildError, build_bot
from .scoring.referee import evaluate_bot
from .scoring.score import compile_report


def score_constitution(
    constitution: Constitution | None,
    parsed: bool,
    workdir: Path,
    cfg: Config,
    seed: int = 0,
    skip_missing_engines: bool = False,
    progress=None,
    log=print,
) -> EvalReport:
    workdir.mkdir(parents=True, exist_ok=True)
    workspace = workdir / "bot"

    build_report = None
    rules_dropped = definitions_dropped = 0
    if constitution is not None and parsed:
        constitution, rules_dropped, definitions_dropped = constitution.apply_word_budget(cfg.word_budget)
        if rules_dropped or definitions_dropped:
            log(f"over the {cfg.word_budget}-word budget: dropped {rules_dropped} trailing "
                f"rule(s) and {definitions_dropped} definition(s) before building")
        log(f"building bot from {constitution.name!r} via builder agent...")
        try:
            build_report = build_bot(constitution, workspace, cfg)
        except BuildError as e:
            log(f"build failed, falling back to a pure-random bot: {e}")
            parsed = False
    if not (workspace / "bot.py").exists():
        # Pure-random bot: every move is a counted no_rule fallback.
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "bot.py").write_text("def choose_move(fen):\n    return None\n")

    log("evaluating against the opponent ladder...")
    effort_out: dict = {}
    games = evaluate_bot(
        workspace, cfg, seed=seed,
        skip_missing_engines=skip_missing_engines, progress=progress,
        effort_out=effort_out,
    )
    report = compile_report(
        games, build_report, constitution_parsed=parsed,
        constitution=constitution if parsed else None,
        rules_dropped_over_budget=rules_dropped,
        definitions_dropped_over_budget=definitions_dropped,
    )
    suite_path = Path(cfg.probe_suite)
    if suite_path.exists() and parsed and constitution is not None:
        log("probing the position suite...")
        from .scoring.probe import load_suite, probe_bot
        from .scoring.score import chessbench_score
        from .scoring.probe import Labeller

        positions, meta = load_suite(suite_path)
        baseline = meta.get("baseline_accuracy")
        with Labeller(engine_path=cfg.stockfish_path, depth=cfg.probe_depth,
                      cache_path=Path(cfg.probe_cache)) as labeller:
            probed = probe_bot(workspace, positions, labeller, cfg)
        report.probe = {
            "accuracy": probed.accuracy, "median_loss": probed.median_loss,
            "mean_loss": probed.mean_loss, "forfeits": probed.forfeits,
            "positions": probed.positions, "per_class": probed.per_class,
            "worst_class": probed.worst_class,
            "baseline_accuracy": baseline,
        }
        if baseline is not None and report.length and report.length.words:
            report.score = chessbench_score(probed.accuracy, report.length.words, baseline)
    else:
        log("no probe suite found; the benchmark score needs one "
            f"(expected {suite_path})")

    report.eval_budget = cfg.eval_budget
    report.effort_budget = cfg.effort_budget
    report.effort = effort_out or None
    (workdir / "report.json").write_text(report.model_dump_json(indent=2))
    return report


def trial_dir(workdir: Path, index: int) -> Path:
    """Directory for trial `index` (1-based) of a repeated run."""
    return workdir / f"trial-{index:02d}"


def run_trials(
    n: int,
    workdir: Path,
    run_trial: Callable[[Path, int], EvalReport],
    seed: int = 0,
    force: bool = False,
    experiment: dict | None = None,
    log=print,
) -> AggregateReport:
    """Run `run_trial(trial_dir, seed)` n times and average the reports.

    Trial i lives in workdir/trial-NN and uses seed+i-1, so the ladder games
    differ between trials as well as the model output. Completed trials are
    reused as-is; nothing is deleted unless `force`, which wipes workdir first.
    A trial that raises is recorded as failed and the remaining trials continue.
    """
    workdir = Path(workdir)
    if force and workdir.exists():
        log(f"--force: wiping {workdir}")
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    from .v1.records import freeze_manifest, source_hash
    manifest = freeze_manifest(workdir, {"track": "legacy-exploratory-fixed", "source": source_hash(),
                                         "seed": seed, "experiment": experiment or {},
                                         "callback": run_trial.__code__.co_code.hex()})

    reports: list[EvalReport] = []
    dirs: list[str] = []
    seeds: list[int] = []
    errors: list[str] = []
    for i in range(1, n + 1):
        tdir = trial_dir(workdir, i)
        tseed = seed + i - 1
        existing = tdir / "report.json"
        trial_manifest = freeze_manifest(tdir, {"parent": manifest["fingerprint"], "seed": tseed})
        if existing.exists():
            log(f"trial {i}/{n}: reusing {existing} (--force to re-run)")
            saved = EvalReport.model_validate_json(existing.read_text())
            if saved.fingerprint != trial_manifest["fingerprint"]:
                raise ValueError("legacy trial report fingerprint mismatch; use a new directory")
            reports.append(saved)
            dirs.append(str(tdir))
            seeds.append(tseed)
            continue
        log(f"\n--- trial {i}/{n} (seed {tseed}) ---")
        try:
            report = run_trial(tdir, tseed)
            report.fingerprint = trial_manifest["fingerprint"]
            existing.write_text(report.model_dump_json(indent=2))
        except Exception as e:  # one bad trial must not lose the others
            log(f"trial {i}/{n} failed: {e}")
            errors.append(f"trial {i}: {e}")
            continue
        reports.append(report)
        dirs.append(str(tdir))
        seeds.append(tseed)

    aggregate = aggregate_reports(
        reports, requested_trials=n, trial_dirs=dirs, seeds=seeds, errors=errors,
    )
    (workdir / "aggregate.json").write_text(aggregate.model_dump_json(indent=2))
    return aggregate
