"""Chessbench v1: executable constitutions, separate strength and human usability."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import chess

from . import author, benchmark, datasets, labels, study, terminal
from .config import (load_settings, load_authoring_data, DEFAULT_AUTHORING_MODE,
                     DEFAULT_AUTHORING_CYCLES, DEFAULT_MAX_TOKENS, DEFAULT_TRIALS, PUBLICATION_TRIALS, DEFAULT_REASONING_EFFORT)
from .guide import complexity, render
from .policy import Policy, load_policy
from .records import digest, write_json, seal, environment, freeze_manifest, interval, verify_source, SourceDrift


def read_json(path):
    return json.loads(Path(path).read_text()) if path else None


class OutputParser(argparse.ArgumentParser):
    """Accept display flags before or after any subcommand."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        output = self.add_mutually_exclusive_group()
        output.add_argument("--pretty", dest="output_format", action="store_const", const="pretty",
                            default=argparse.SUPPRESS, help="readable terminal summaries; saved artifacts stay JSON")
        output.add_argument("--json", dest="output_format", action="store_const", const="json",
                            default=argparse.SUPPRESS, help="JSON terminal output (default)")


def print_output(args, kind, data):
    print(terminal.render(kind, data) if args.output_format == "pretty" else json.dumps(data, indent=2))


def progress(message):
    print(message, file=sys.stderr, flush=True)


def policy_path(value):
    path = Path(value)
    return path / "constitution.json" if path.is_dir() else path


def settings_for(args):
    overrides = {key: getattr(args, flag, None) for key, flag in (
        ("seed", "seed"), ("effort_budget", "effort_budget"), ("games_per_opponent", "games"))}
    return load_settings(args.config, **overrides)


def cmd_validate(args):
    policy = load_policy(policy_path(args.constitution))
    metrics = complexity(policy, settings_for(args))
    if metrics["guide_words"] > settings_for(args).word_budget:
        raise ValueError("rendered guide exceeds the word budget; repair the constitution")
    print_output(args, "validate", {"valid": True, "name": policy.name, **metrics})


def cmd_build(args):
    from .records import environment, freeze_manifest
    policy = load_policy(policy_path(args.constitution))
    cfg = settings_for(args)
    if complexity(policy, cfg)["guide_words"] > cfg.word_budget:
        raise ValueError("rendered guide exceeds the word budget")
    freeze_manifest(args.workspace, {"environment": environment(), "policy": policy.model_dump(), "settings": cfg.model_dump()})
    write_json(args.workspace / "constitution.json", policy.model_dump(exclude_none=True))
    (args.workspace / "guide.md").write_text(render(policy, cfg))
    print(f"Validated constitution and deterministic guide: {args.workspace}")


def cmd_trace(args):
    policy = load_policy(policy_path(args.constitution))
    board = chess.Board(args.fen)
    for move in args.moves:
        board.push_uci(move)
    decision = benchmark.interpreter(policy, settings_for(args)).decide(board)
    artifact = seal({**decision.to_dict(), "policy_sha256": digest(policy.model_dump()),
                     "environment": environment(), "settings": settings_for(args).model_dump(),
                     "initial_fen": args.fen, "moves": args.moves})
    if args.out:
        write_json(args.out, artifact)
        if args.output_format == "pretty":
            print_output(args, "trace", artifact)
        progress(f"{decision.status}: {decision.move}; {decision.effort['spent']} work units; trace: {args.out}")
    else:
        print_output(args, "trace", artifact)


def cmd_score(args):
    policy = load_policy(policy_path(args.constitution))
    cfg = settings_for(args)
    suite = datasets.load_suite(args.suite) if args.suite else None
    labelled = read_json(args.labels)
    if labelled and suite is None:
        raise ValueError("--labels requires --suite")
    openings = datasets.load_suite(args.openings) if args.openings else None
    reports = []
    for i in range(args.trials):
        trial_cfg = cfg.model_copy(update={"seed": cfg.seed + i})
        out = args.workdir / f"trial-{i + 1:02d}"
        progress(f"Evaluating {policy.name}: trial {i + 1}/{args.trials}")
        report = benchmark.run(policy, trial_cfg, out, suite=suite, labels=labelled, openings=openings)
        reports.append({"path": str(out), "strength": report["strength"], "execution": report["execution"]})
    print_output(args, "score", {"trials": reports, "usability": "not measured; use study prepare/analyse"})


def cmd_probe(args):
    suite = datasets.load_suite(args.suite)
    result = benchmark.probe(load_policy(policy_path(args.constitution)), suite,
                             settings_for(args), read_json(args.labels), traces=args.traces)
    write_json(args.out, result)
    print_output(args, "probe", {k: v for k, v in result.items() if k not in ("rows", "per_class")})
    progress(f"Report: {args.out}")


def cmd_sensitivity(args):
    cfg, policy = settings_for(args), load_policy(policy_path(args.constitution))
    suite, lab = datasets.load_suite(args.suite), read_json(args.labels)
    output = []
    for budget in args.budgets:
        for profile in ("base", "arithmetic", "comparison", "attack", "memory", "imagine"):
            costs = dict(cfg.costs)
            if profile != "base":
                costs[profile] *= 2
            trial_cfg = cfg.model_copy(update={"effort_budget": budget, "costs": costs,
                                              "tier": f"guide{cfg.word_budget}-work{budget}-{profile}"})
            report = benchmark.probe(policy, suite, trial_cfg, lab)
            output.append({"budget": budget, "doubled_cost": profile, "accuracy": report.get("accuracy"),
                           "execution": report["execution"], "effort_p95": benchmark.percentile([r["effort"]["spent"] for r in report["rows"]], .95)})
    write_json(args.out, seal({"policy_sha256": digest(policy.model_dump()), "suite_sha256": digest(suite.model_dump()),
                              "environment": environment(), "base_settings": cfg.model_dump(),
                              "label_sha256": lab["content_sha256"] if lab else None,
                              "rows": output, "note": "Sensitivity to provisional costs; no human usability inference"}))
    print(f"Saved {len(output)} budget/cost scenarios to {args.out}")


def authoring_inputs(args):
    configured = load_authoring_data(args.config)
    if args.mode == "development":
        suite_path = args.dev_suite or configured["dev_suite"]
        label_path = args.dev_labels or configured["dev_labels"]
        if not suite_path or not label_path:
            raise ValueError("development mode requires --dev-suite and --dev-labels, or dev_suite/dev_labels in [authoring]")
    else:
        # Explicit ablations do not inherit the configured development data.
        suite_path, label_path = args.dev_suite, args.dev_labels
    dev = datasets.load_suite(suite_path) if suite_path else None
    public_labels = read_json(label_path)
    args.cycles = author.validate_options(args.mode, args.cycles, args.max_tokens,
                                         args.temperature, dev, public_labels)
    author.reasoning_options(args.reasoning_effort, args.reasoning_max_tokens, args.max_tokens)
    return dev, public_labels, configured


def cmd_generate(args):
    dev, public_labels, _ = authoring_inputs(args)
    session = author.generate(args.model, settings_for(args), args.out, mode=args.mode,
                              cycles=args.cycles, max_tokens=args.max_tokens, temperature=args.temperature,
                              dev_suite=dev, dev_labels=public_labels, dev_games=args.dev_games,
                              reasoning_effort=args.reasoning_effort, reasoning_max_tokens=args.reasoning_max_tokens)
    print(f"{session['status']}: {args.out}")
    return 0 if session["status"] == "valid" else 1


def cmd_compare(args):
    cfg = settings_for(args)
    args.trials = args.trials if args.trials is not None else PUBLICATION_TRIALS if args.publication else DEFAULT_TRIALS
    if args.publication and args.trials < PUBLICATION_TRIALS:
        raise ValueError(f"--publication requires at least {PUBLICATION_TRIALS} independent trials per model")
    if len(set(args.models)) != len(args.models):
        raise ValueError("model IDs must be unique; use --trials for independent repeats")
    dev, public_labels, configured = authoring_inputs(args)
    final_path = args.suite or configured["test_suite"]
    final_label_path = args.labels or configured["test_labels"]
    final_suite = datasets.load_suite(final_path) if final_path else None
    final_labels = read_json(final_label_path)
    if final_labels is not None and final_suite is None:
        raise ValueError("--labels requires --suite (or test_suite in [authoring])")
    if final_suite and final_suite.split != "test":
        raise ValueError("compare final evaluation requires a test split")
    if final_suite and final_labels is None:
        raise ValueError("final test evaluation requires matching frozen --labels (or test_labels in [authoring])")
    if final_labels is not None:
        labels.validate_labels(final_suite, final_labels)
    if dev and final_suite:
        datasets.check_splits(dev, final_suite)
    if final_suite:
        public = author.public_protocol()
        fixtures = public["positions"] + (public["scenarios"] if args.mode == "development" and args.dev_games else [])
        public_boards = {chess.Board(task["fen"]).epd() for task in fixtures}
        if any(p.board().epd() in public_boards for p in final_suite.positions):
            raise ValueError("test suite overlaps public execution/game fixtures; choose separate test positions")
    if args.publication and (dev is None or dev.source_kind != "human" or
                             final_suite is None or final_suite.source_kind != "human"):
        raise ValueError("--publication requires public development and separate test suites from human games, with matching frozen labels; synthetic fixtures are for local tests")
    if (args.runs_dir / "comparison.json").exists() and not (args.runs_dir / "manifest.json").exists():
        raise ValueError("existing comparison has no protocol manifest; use a new runs directory")
    protocol = {"mode": args.mode, "cycles": args.cycles, "max_tokens_per_request": args.max_tokens,
                "reasoning": author.reasoning_options(args.reasoning_effort, args.reasoning_max_tokens, args.max_tokens),
                "provider": {"require_parameters": True}, "selection": author.SELECTION if args.mode == "development" else "last executable candidate",
                "development_games": author.public_protocol() if args.mode == "development" and args.dev_games else None,
                "temperature": args.temperature, "trials_per_model": args.trials,
                "purpose": "publication" if args.publication else "development",
                "aggregation": "mean of all independent trials; invalid submissions score zero"}
    manifest = freeze_manifest(args.runs_dir, {"kind": "model-comparison-v1", "environment": environment(),
                               "settings": cfg.model_dump(), "opponents": [benchmark.opponent_spec(o) for o in cfg.opponents],
                               "models": args.models, "protocol": protocol,
                               "development_suite": digest(dev.model_dump()) if dev else None,
                               "development_labels": public_labels["content_sha256"] if public_labels else None,
                               "test_suite": digest(final_suite.model_dump()) if final_suite else None,
                               "test_labels": final_labels["content_sha256"] if final_labels else None})
    progress(f"{protocol['purpose']}: {args.trials} trial(s) per model, {args.cycles} round(s), "
             f"{args.max_tokens} tokens per round; development data: {dev.source_kind if dev else 'none'}")
    attempts = []
    for model in args.models:
        for i in range(args.trials):
            verify_source(manifest["environment"])
            trial_cfg = cfg.model_copy(update={"seed": cfg.seed + i})
            directory = args.runs_dir / f"{model.replace('/', '--')}--{args.mode}" / f"trial-{i + 1:02d}"
            provenance = {"model": model, "mode": args.mode, "cycles": args.cycles,
                          "max_tokens_per_request": args.max_tokens, "temperature": args.temperature,
                          "comparison_fingerprint": manifest["fingerprint"], "purpose": protocol["purpose"],
                          "author_protocol": {**protocol, "development_suite": manifest["development_suite"],
                                              "development_labels": manifest["development_labels"]}}
            progress(f"{model}: trial {i + 1}/{args.trials}")
            try:
                session = author.generate(model, trial_cfg, directory / "author" / "session.json",
                                          mode=args.mode, cycles=args.cycles, max_tokens=args.max_tokens,
                                          temperature=args.temperature, dev_suite=dev, dev_labels=public_labels,
                                          dev_games=args.dev_games, reasoning_effort=args.reasoning_effort,
                                          reasoning_max_tokens=args.reasoning_max_tokens, expected_environment=manifest["environment"])
                verify_source(manifest["environment"])
                provenance["author_fingerprint"] = session["fingerprint"]
                provenance["protocol_compliant"] = session["protocol_compliant"]
                if session["status"] != "valid":
                    report = {"status": session["status"], "provenance": provenance,
                              "reason": session.get("stopped_reason") or "no executable policy within the declared authoring budget"}
                else:
                    report = benchmark.run(Policy.model_validate(session["constitution"]), trial_cfg,
                                           directory / "evaluation", suite=final_suite, labels=final_labels, provenance=provenance)
            except SourceDrift:
                raise
            except Exception as exc:
                report = {"status": "infrastructure_failure", "provenance": provenance,
                          "error": f"{type(exc).__name__}: {exc}"}
            attempt = {"model": model, "trial": i + 1, "path": str(directory), "status": report["status"],
                       "protocol_compliant": provenance.get("protocol_compliant"),
                       "score": report.get("strength", {}).get("conservative_score", {}).get("mean") if report["status"] == "complete" else 0 if report["status"] in ("invalid_submission", "output_truncated") else None}
            if report["status"] != "complete":
                write_json(directory / "failure.json", report)
            elif (directory / "failure.json").exists():
                # Preserve prior failure history without treating it as current.
                write_json(directory / "failure.json", {"status": "resolved", "provenance": provenance})
            attempts.append(attempt)
    summaries = {}
    for model in args.models:
        subset = [a for a in attempts if a["model"] == model]
        scores = [a["score"] for a in subset if a["score"] is not None]
        failures = sum(a["status"] == "infrastructure_failure" for a in subset)
        refusals = sum(a["status"] == "provider_refusal" for a in subset)
        anomalies = sum(a.get("protocol_compliant") is False for a in subset)
        unverified = sum(a.get("protocol_compliant") is None for a in subset)
        eligible = args.publication and not (failures or refusals or anomalies or unverified)
        uncertainty = interval([(str(a["trial"]), a["score"]) for a in subset if a["score"] is not None])
        summaries[model] = {"requested": len(subset), "complete": sum(a["status"] == "complete" for a in subset),
                            "invalid": sum(a["status"] in ("invalid_submission", "output_truncated") for a in subset), "infrastructure_failures": failures,
                            "provider_refusals": refusals, "output_truncated": sum(a["status"] == "output_truncated" for a in subset),
                            "accounting_anomalies": anomalies,
                            "accounting_unverified": unverified,
                            "score_including_invalid": sum(scores) / len(scores) if scores else None,
                            "score_interval": uncertainty, "rankable": eligible,
                            "publication_eligible": eligible,
                            "completion_rate": sum(a["status"] == "complete" for a in subset) / len(subset)}
    summary = seal({"fingerprint": manifest["fingerprint"], "protocol": protocol,
                    "models": summaries, "attempts": attempts,
                    "note": "Invalid/truncated submissions score zero. Provider refusals have no chess score and prevent ranking, as do infrastructure failures, reported token-cap violations, and missing token accounting. Development runs are previews. Publication eligibility requires at least five trials and human-game development/test data; it does not establish human usability or adequate statistical power."})
    verify_source(manifest["environment"])
    write_json(args.runs_dir / "comparison.json", summary)
    print_output(args, "compare", summary)
    return 1 if any(a["status"] != "complete" for a in attempts) else 0


def cmd_study_prepare(args):
    participants = [study.Participant.model_validate(p) for p in read_json(args.participants)]
    manifest = study.prepare(load_policy(policy_path(args.constitution)), datasets.load_suite(args.suite),
                             participants, settings_for(args), args.out, labels=read_json(args.labels),
                             seed=args.seed, training_minutes=args.training_minutes,
                             decision_seconds=args.decision_seconds, mode=args.mode, population=args.population)
    print(f"Study packets: {args.out}; fingerprint: {manifest['fingerprint']}")


def cmd_study_analyse(args):
    merged = None
    for path in args.responses:
        data = study.Responses.model_validate(read_json(path))
        if merged is None:
            merged = data
        else:
            if (merged.study_fingerprint, merged.observation_kind) != (data.study_fingerprint, data.observation_kind):
                raise ValueError("cannot mix studies or synthetic and human observations")
            merged.positions.extend(data.positions)
            merged.games.extend(data.games)
            merged.retention.extend(data.retention)
            if set(merged.training_seconds) & set(data.training_seconds):
                raise ValueError("duplicate training observations")
            merged.training_seconds.update(data.training_seconds)
    report = study.analyse(args.study_dir, merged)
    write_json(args.out, report)
    print(f"{report['usability_status']}: {args.out}")


def positive(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def main(argv=None):
    parser = OutputParser(prog="chessbench", description=__doc__)
    parser.set_defaults(output_format="json")
    parser.add_argument("--config", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate", help="typecheck a policy and check the rendered guide budget")
    p.add_argument("constitution"); p.set_defaults(func=cmd_validate)
    p = sub.add_parser("schema", help="emit the executable constitution JSON schema")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=lambda a: write_json(a.out, Policy.model_json_schema()))
    p = sub.add_parser("build", help="validate and render a deterministic guide; no LLM compiler")
    p.add_argument("constitution"); p.add_argument("--workspace", type=Path, default=Path("bot_workspace/v1")); p.set_defaults(func=cmd_build)
    p = sub.add_parser("trace", help="execute one position with a full decision trace")
    p.add_argument("constitution"); p.add_argument("--fen", default=chess.STARTING_FEN)
    p.add_argument("--moves", nargs="*", default=[]); p.add_argument("--out", type=Path)
    p.add_argument("--effort-budget", type=positive); p.set_defaults(func=cmd_trace)
    for name in ("score", "evaluate"):
        p = sub.add_parser(name, help="play paired-color games and report strength separately from usability")
        p.add_argument("constitution"); p.add_argument("--workdir", type=Path, default=Path("runs/v1/local"))
        p.add_argument("--suite", type=Path); p.add_argument("--labels", type=Path); p.add_argument("--openings", type=Path)
        p.add_argument("--seed", type=int); p.add_argument("--effort-budget", type=positive); p.add_argument("--games", type=positive)
        p.add_argument("-n", "--trials", type=positive, default=1); p.set_defaults(func=cmd_score)
    p = sub.add_parser("probe", help="diagnose a policy on distinct positions with frozen labels")
    p.add_argument("constitution"); p.add_argument("--suite", type=Path, required=True)
    p.add_argument("--labels", type=Path); p.add_argument("--effort-budget", type=positive)
    p.add_argument("--traces", action="store_true"); p.add_argument("--out", type=Path, default=Path("probe-v1.json")); p.set_defaults(func=cmd_probe)
    p = sub.add_parser("sensitivity", help="sweep operation costs and budget tiers")
    p.add_argument("constitution"); p.add_argument("--suite", type=Path, required=True); p.add_argument("--labels", type=Path)
    p.add_argument("--budgets", type=positive, nargs="+", default=[500, 1500, 3000]); p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_sensitivity)
    p = sub.add_parser("suite", help="import PGN, migrate exploratory data, or check independent splits")
    ss = p.add_subparsers(dest="suite_command", required=True)
    q = ss.add_parser("import-pgn"); q.add_argument("pgn", type=Path); q.add_argument("--out", type=Path, required=True)
    q.add_argument("--seed", type=int, default=0); q.add_argument("--per-game", type=positive, default=8)
    q.add_argument("--min-ply", type=int, default=12); q.add_argument("--source-kind", choices=["human", "synthetic"], default="human")
    q.add_argument("--min-rating", type=int); q.add_argument("--max-rating", type=int); q.add_argument("--min-base-seconds", type=positive); q.add_argument("--max-games", type=positive)
    q.set_defaults(func=lambda a: print({k: len(v.positions) for k, v in datasets.import_pgn(a.pgn, a.out, seed=a.seed, per_game=a.per_game, min_ply=a.min_ply, source_kind=a.source_kind, min_rating=a.min_rating, max_rating=a.max_rating, min_base_seconds=a.min_base_seconds, max_games=a.max_games).items()}))
    q = ss.add_parser("migrate"); q.add_argument("legacy", type=Path); q.add_argument("--out", type=Path, required=True)
    q.set_defaults(func=lambda a: print(f"Migrated {len(datasets.migrate_legacy(a.legacy, a.out).positions)} exploratory positions; history/source games remain unknown"))
    q = ss.add_parser("check"); q.add_argument("first", type=Path); q.add_argument("second", type=Path)
    q.set_defaults(func=lambda a: datasets.check_splits(datasets.load_suite(a.first), datasets.load_suite(a.second)))
    q = ss.add_parser("challenge"); q.add_argument("--suite", type=Path, required=True); q.add_argument("--labels", type=Path, required=True); q.add_argument("--out", type=Path, required=True)
    q.set_defaults(func=lambda a: labels.challenge_subset(datasets.load_suite(a.suite), read_json(a.labels), a.out))
    p = sub.add_parser("label", help="freeze raw root-MultiPV labels with a second verification pass")
    p.add_argument("--suite", type=Path, required=True); p.add_argument("--out", type=Path, required=True)
    p.add_argument("--engine", default="stockfish"); p.add_argument("--nodes", type=positive, default=20000); p.add_argument("--verify-nodes", type=positive, default=40000)
    p.set_defaults(func=lambda a: print(f"Labelled {len(labels.label_suite(datasets.load_suite(a.suite), a.engine, nodes=a.nodes, verify_nodes=a.verify_nodes, out=a.out)['positions'])} positions"))
    for name in ("generate", "compare"):
        p = sub.add_parser(name, help="author policies with a bounded API-only model session")
        p.add_argument("--mode", choices=["single", "recursive", "development"], default=DEFAULT_AUTHORING_MODE,
                       help="authoring track (default: development with measured public feedback)")
        p.add_argument("--cycles", type=positive, help=f"rounds per trial (default: {DEFAULT_AUTHORING_CYCLES}; 1 in single mode)")
        p.add_argument("--max-tokens", type=positive, default=DEFAULT_MAX_TOKENS,
                       help=f"completion-token cap per round (default: {DEFAULT_MAX_TOKENS})")
        reasoning = p.add_mutually_exclusive_group()
        reasoning.add_argument("--reasoning-effort", choices=["none", "minimal", "low", "medium", "high"], default=DEFAULT_REASONING_EFFORT,
                               help="explicit provider reasoning effort (default: low)")
        reasoning.add_argument("--reasoning-max-tokens", type=positive,
                               help="token reasoning cap for supporting providers; must leave 4096 tokens for policy JSON")
        p.add_argument("--no-dev-games", dest="dev_games", action="store_false", help="explicit ablation: position feedback only")
        p.add_argument("--temperature", type=float, default=.7); p.add_argument("--seed", type=int)
        p.add_argument("--dev-suite", type=Path, help="public suite; defaults to [authoring].dev_suite")
        p.add_argument("--dev-labels", type=Path, help="frozen public labels; defaults to [authoring].dev_labels")
        if name == "generate":
            p.add_argument("--model", required=True); p.add_argument("--out", type=Path, default=Path("runs/v1/session/session.json")); p.set_defaults(func=cmd_generate)
        else:
            p.add_argument("--models", nargs="+", required=True); p.add_argument("--runs-dir", type=Path, default=Path("runs/v1/models"))
            p.add_argument("-n", "--trials", type=positive, help="independent trials per model (default: 1 locally, 5 with --publication)")
            p.add_argument("--publication", action="store_true", help="prepare a comparison with at least five trials and human-game development/test data; does not publish externally")
            p.add_argument("--suite", type=Path, help="final test suite; defaults to [authoring].test_suite")
            p.add_argument("--labels", type=Path, help="frozen test labels; defaults to [authoring].test_labels")
            p.set_defaults(func=cmd_compare)
    p = sub.add_parser("leaderboard", help="group compatible v1 runs; show strength/work tradeoffs")
    p.add_argument("--runs-dir", type=Path, default=Path("runs/v1"))
    p.add_argument("--study-reports", type=Path, nargs="*")
    p.set_defaults(func=lambda a: print_output(a, "leaderboard", benchmark.leaderboard(a.runs_dir, a.study_reports)))
    p = sub.add_parser("study", help="prepare participant packets and analyze observed human outcomes")
    ss = p.add_subparsers(dest="study_command", required=True)
    q = ss.add_parser("prepare"); q.add_argument("constitution"); q.add_argument("--suite", type=Path, required=True)
    q.add_argument("--participants", type=Path, required=True); q.add_argument("--labels", type=Path); q.add_argument("--out", type=Path, required=True)
    q.add_argument("--seed", type=int, default=0); q.add_argument("--training-minutes", type=int, default=20); q.add_argument("--decision-seconds", type=positive, default=90)
    q.add_argument("--mode", choices=["execution", "advice"], default="execution")
    q.add_argument("--population", default="Casual adults who know the legal rules of chess"); q.set_defaults(func=cmd_study_prepare)
    q = ss.add_parser("analyse"); q.add_argument("study_dir", type=Path); q.add_argument("--responses", nargs="+", type=Path, required=True); q.add_argument("--out", type=Path, required=True)
    q.set_defaults(func=cmd_study_analyse)
    q = ss.add_parser("calibrate"); q.add_argument("report", type=Path); q.add_argument("--out", type=Path, required=True); q.add_argument("--seed", type=int, default=0)
    q.set_defaults(func=lambda a: write_json(a.out, study.calibrate(read_json(a.report), a.seed)))
    q = ss.add_parser("plan"); q.add_argument("report", type=Path); q.add_argument("--out", type=Path, required=True)
    q.add_argument("--effect", type=float, default=.1); q.add_argument("--power", type=float, default=.8); q.add_argument("--alpha", type=float, default=.05)
    q.set_defaults(func=lambda a: write_json(a.out, study.plan_sample_size(read_json(a.report), effect=a.effect, power=a.power, alpha=a.alpha)))
    args = parser.parse_args(argv)
    try:
        result = args.func(args)
        return result if type(result) is int else 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"chessbench: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
