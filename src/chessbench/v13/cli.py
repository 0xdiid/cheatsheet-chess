"""An opinionated chess-constitution benchmark: evaluate MODEL or compare MODELS."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import statistics
import sys
import uuid

import chess

from . import author, benchmark, fixtures, guide, study
from .baselines import baseline
from .config import DEEP, DEFAULTS, SHALLOW, TRIALS
from .policy import Constitution, load
from .provider import Gateway, ProviderError
from .records import digest, environment, freeze_manifest, interval, read_sealed, seal, verify_source, write_json, SourceDrift
from .runtime import Interpreter
from .vocabulary import CATALOG


def progress(message):
    print(message, file=sys.stderr, flush=True)


def slug(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "--", value).strip(".-")[:100] or "model"


def protocol_id(settings):
    return digest({"environment": environment(), "settings": settings.model_dump(),
                   "author": author.AUTHOR_SPEC, "score": benchmark.SCORE_SPEC,
                   "development": fixtures.protocol("development")["sha256"], "test": fixtures.protocol("test")["sha256"]})[:16]


def local_policy(target):
    if target.startswith("baseline:"): return baseline(target.split(":", 1)[1])
    path = Path(target)
    if path.is_dir(): path /= "constitution.json"
    if path.is_file():
        try: return load(path)
        except ValueError as exc:
            raise ValueError(f"Cannot load v1.6 constitution {path}. For old policies use --v1.2. {exc}") from exc
    if target.endswith(".json") or target.startswith(("./", "../", "/")):
        raise FileNotFoundError(f"constitution not found: {target}")
    return None


def settings_for(args):
    base = SHALLOW if getattr(args, "shallow", False) else DEEP if getattr(args, "deep", False) else DEFAULTS
    return base.model_copy(update={"games_per_opponent": 2, "max_plies": 60}) if getattr(args, "quick", False) else base


def output_root(args):
    root = args.out
    if getattr(args, "fresh", False):
        root = root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6])
    return root


def value_text(value): return "N/A" if value is None else f"{value:.1f}"


def render_summary(data):
    heading = "Chessbench 1.6" + (" — CUSTOM QUICK CHECK" if not data.get("default_protocol", True) else "")
    lines = [heading, "", f"{'Model / constitution':<42} {'Score /100':>10} {'Spread':>7} {'Trials':>7} {'Arena':>8} {'Convert':>8} {'Tactics':>8} {'Complete':>9}", "-" * 107]
    for row in data["results"]:
        details = row.get("components") or {}
        percent = lambda key: f"{100 * details[key]:.0f}%" if key in details else "—"
        spread = "—" if row.get("spread") is None else f"±{row['spread']:.1f}"
        counted = f"{row.get('scored_trials', 1)}/{row.get('trials', 1)}"
        lines.append(f"{row['model']:<42} {value_text(row.get('score')):>10} {spread:>7} {counted:>7} {percent('arena'):>8} {percent('conversion'):>8} {percent('tactics'):>8} {percent('completion'):>9}")
        if row["status"] != "complete": lines.append(f"  {row['status']}: {row.get('error') or 'See saved trial records.'}")
        if row.get("known_cost") is not None and row.get("authoring"):
            a = row["authoring"]
            lines.append(f"  {a['valid_drafts']} valid drafts; {a['chess_revisions']} chess revisions; known cost ${row['known_cost']:.4f}" +
                         (" (some request costs unknown)" if row.get("unknown_cost_responses") else ""))
        if row.get("guide"): lines.append(f"  Guide: {row['guide']}")
    control = data.get("reference_score")
    if control is not None: lines += ["", f"Shared-vocabulary reference: {control:.1f}/100. Higher is better. Score is the mean of the scored trials; spread is their standard deviation."]
    else: lines += ["", "Strength of a written procedure run by a fixed, limited executor. Not Elo."]
    if data.get("trials", 1) == 1: lines.append("One authored artifact per model; single trials vary by several points, so this is not a model ranking.")
    if data.get("path"): lines.append(f"Report: {data['path']}")
    return "\n".join(lines)


def emit(args, data):
    print(json.dumps(data, indent=2) if args.output_format == "json" else render_summary(data))


def prepared_plan(target, gateway, root, identity):
    alias_path = root / "providers" / slug(target) / f"{identity}.json"
    if alias_path.exists(): return read_sealed(alias_path)["plan"]
    plan = gateway.preflight(target)
    canonical_path = root / "providers" / slug(plan["model"]) / f"{identity}.json"
    if canonical_path.exists(): plan = read_sealed(canonical_path)["plan"]
    else: write_json(canonical_path, seal({"plan": plan}))
    if alias_path != canonical_path: write_json(alias_path, seal({"plan": plan}))
    return plan


def model_trial(target, gateway, root, settings, trial, identity, prepared=None):
    if prepared is not None: target = prepared["model"]
    location = root / "models" / slug(target) / identity / f"trial-{trial:02d}"
    plan_path = location / "provider.json"
    try:
        if plan_path.exists():
            plan = read_sealed(plan_path)["plan"]
        else:
            plan = prepared or gateway.preflight(target)
            write_json(plan_path, seal({"plan": plan, "requested_model": target}))
        progress(f"{plan['model']}: provider {plan['provider_tag']}; {plan['output_mode']} output; "
                 f"reasoning {plan['reasoning']}; temperature {plan['temperature'] if plan['temperature'] is not None else 'provider default'}")
        trial_settings = settings.model_copy(update={"seed": settings.seed + trial - 1})
        session = author.generate(plan, gateway, location / "author", trial_settings, progress=progress)
        row = {"model": plan["model"], "trial": trial, "path": str(location), "status": session["status"],
               "score": 0 if session["status"] == "invalid_submission" else None, "error": session.get("error"),
               "known_cost": session["known_cost"], "unknown_cost_responses": session["unknown_cost_responses"],
               "accounting": session["accounting"], "authoring": {k: session[k] for k in ("valid_drafts", "chess_revisions", "selected_round")}}
        if session["status"] == "valid":
            report = benchmark.run(Constitution.model_validate(session["constitution"]), location / "evaluation", trial_settings,
                progress=progress, provenance={"model": plan["model"], "author_fingerprint": session["fingerprint"], "trial": trial})
            row.update(status="complete", score=report["score"]["value"], components=report["score"],
                       guide=str(location / "evaluation" / "guide.md"), report=str(location / "evaluation" / "report.json"))
            copied = author.copied_from(session["constitution"])
            if copied:
                row.update(status="copied_baseline", artifact_score=row["score"], score=None,
                           error=f"Submission duplicates the published {copied} procedure; artifact result retained separately.")
            elif session["accounting"] == "violated":
                row.update(status="protocol_violation", artifact_score=row["score"], score=None,
                           error="Provider-reported token usage exceeded the authoring protocol; artifact result retained separately.")
        write_json(location / "result.json", seal(row))
        return row
    except SourceDrift:
        raise
    except (ProviderError, ValueError, RuntimeError, OSError) as exc:
        row = {"model": target, "trial": trial, "path": str(location), "status": "infrastructure_failure", "score": None, "error": str(exc)}
        write_json(location / "failure.json", seal(row))
        return row


def evaluate_targets(args):
    targets = getattr(args, "targets", None) or getattr(args, "models", None) or [args.target]
    if getattr(args, "targets", None) and getattr(args, "models", None):
        raise ValueError("use positional model IDs or --models, not both")
    if len(set(targets)) != len(targets): raise ValueError("duplicate targets; use --trials for independent authoring trials")
    settings, root = settings_for(args), output_root(args)
    fixtures.validate_splits()
    identity = protocol_id(settings)
    policies = [local_policy(target) for target in targets]
    gateway = Gateway()
    try:
        # Resolve aliases and check every endpoint before issuing a paid request.
        plans, errors = {}, {}
        for target, policy in zip(targets, policies):
            if policy is not None: continue
            try: plans[target] = prepared_plan(target, gateway, root, identity)
            except ProviderError as exc: errors[target] = str(exc)
        resolved = [plan["model"] for plan in plans.values()]
        if len(set(resolved)) != len(resolved):
            raise ValueError("two targets resolve to the same model; use --trials for independent authoring trials")
        # Fail cheaply if nothing can call the provider. Saved complete sessions
        # are still usable without credentials or network access.
        if not gateway.api_key and any(not (root / "models" / slug(plan["model"]) / identity / f"trial-{trial:02d}" / "author" / "session.json").exists()
                                       for plan in plans.values() for trial in range(1, args.trials + 1)):
            raise ProviderError("Set OPENROUTER_API_KEY, then rerun the same command. No other configuration is required. Try evaluate baseline:reference locally.")
        comparison_dir = root / "comparisons" / digest([identity, targets, args.trials])[:16]
        manifest = freeze_manifest(comparison_dir, {"kind": "constitution-comparison-1.6", "environment": environment(),
            "protocol_id": identity, "settings": settings.model_dump(), "targets": targets, "trials": args.trials,
            "author_spec": author.AUTHOR_SPEC, "score_spec": benchmark.SCORE_SPEC})
        rows, attempts = [], []
        for target, policy in zip(targets, policies):
            subset = []
            # Trials are independent authoring attempts; a fixed local constitution needs only one evaluation.
            for trial in range(1, (args.trials if policy is None else 1) + 1):
                verify_source(manifest["environment"])
                if policy is not None:
                    out = root / "local" / slug(policy.name) / digest([identity, policy.model_dump(), trial])[:16]
                    report = benchmark.run(policy, out, settings.model_copy(update={"seed": settings.seed + trial - 1}), progress=progress)
                    row = {"model": target, "trial": trial, "status": "complete", "score": report["score"]["value"],
                           "components": report["score"], "guide": str(out / "guide.md"), "report": str(out / "report.json"), "path": str(out)}
                elif target in errors:
                    row = {"model": target, "trial": trial, "status": "infrastructure_failure", "score": None,
                           "path": str(comparison_dir), "error": errors[target]}
                else:
                    row = model_trial(target, gateway, root, settings, trial, identity, plans[target])
                subset.append(row); attempts.append(row)
            known = [r["score"] for r in subset if r["score"] is not None]
            complete = all(r["status"] == "complete" for r in subset)
            # A failed trial (provider outage, protocol violation) is reported, not allowed to erase the others.
            row = {"model": target, "status": "complete" if complete else "partial" if known else "incomplete", "trials": len(subset),
                   "scored_trials": len(known), "score": statistics.fmean(known) if known else None,
                   "spread": statistics.stdev(known) if len(known) > 1 else None,
                   "trial_interval": interval([(str(r["trial"]), r["score"]) for r in subset if r["score"] is not None]),
                   "error": next((r.get("error") or r["status"] for r in subset if r["status"] != "complete"), None),
                   "paths": [r["path"] for r in subset]}
            component_rows = [r["components"] for r in subset if "components" in r]
            if component_rows:
                row["components"] = {k: statistics.fmean(r[k] for r in component_rows) for k in ("arena", "conversion", "tactics", "completion", "guide_factor")}
            if len(subset) == 1:
                row.update({k: subset[0][k] for k in ("guide", "authoring", "known_cost", "unknown_cost_responses", "accounting") if k in subset[0]})
            elif policy is None:
                row["known_cost"] = sum(r.get("known_cost", 0) for r in subset)
                row["unknown_cost_responses"] = sum(r.get("unknown_cost_responses", 0) for r in subset)
            rows.append(row)
        # A shared control makes the absolute proxy interpretable. It is local,
        # deterministic, and cached once per protocol/settings combination.
        control = None
        if any(row["status"] == "complete" for row in rows):
            # The reference sheet calculates, so the shallow tier is anchored on the principles sheet.
            anchor = baseline("reference" if settings.calculations else "principles")
            existing = next((r for r in attempts if r["status"] == "complete" and local_policy(r["model"]) == anchor), None)
            control = existing["score"] if existing else benchmark.run(anchor, root / "controls" / identity, settings, progress=progress,
                                    provenance={"author": "published shared-vocabulary reference"})["score"]["value"]
        data = {"version": "1.6", "fingerprint": manifest["fingerprint"], "protocol_id": identity,
                "default_protocol": settings == DEFAULTS, "trials": args.trials, "results": rows, "attempts": attempts,
                "reference_score": control, "score_spec": benchmark.SCORE_SPEC,
                "path": str(comparison_dir / "comparison.json")}
        verify_source(manifest["environment"])
        write_json(comparison_dir / "comparison.json", seal(data))
        (comparison_dir / "summary.txt").write_text(render_summary(data) + "\n")
        emit(args, data)
        return 0 if all(r["status"] == "complete" for r in rows) else 1
    finally:
        gateway.close()


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        display = self.add_mutually_exclusive_group()
        display.add_argument("--json", dest="output_format", action="store_const", const="json", default=argparse.SUPPRESS,
                             help="machine-readable output; artifacts are always JSON")
        display.add_argument("--pretty", dest="output_format", action="store_const", const="pretty", default=argparse.SUPPRESS,
                             help="readable output (default)")


def positive(value):
    value = int(value)
    if not 1 <= value <= 20: raise argparse.ArgumentTypeError("must be between 1 and 20")
    return value


def require_policy(target):
    policy = local_policy(target)
    if policy is None: raise ValueError("this command needs a local constitution or baseline:reference")
    return policy


def main(argv=None):
    parser = Parser(prog="chessbench", description=__doc__)
    parser.set_defaults(output_format="pretty")
    parser.add_argument("--version", action="version", version="chessbench protocol 1.6")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("evaluate", "score", "compare"):
        p = sub.add_parser(command, help="author and evaluate model IDs, or evaluate a local constitution")
        if command == "compare":
            p.add_argument("targets", nargs="*")
            p.add_argument("--models", nargs="+")
        else: p.add_argument("target", help="provider/model, unique short model ID, constitution.json, or baseline:reference")
        p.add_argument("--out", "--runs-dir", "--workdir", type=Path, default=Path("runs/v1_6"))
        p.add_argument("--trials", "-n", type=positive, default=TRIALS)
        p.add_argument("--fresh", action="store_true", help="start a fresh run; default resumes matching checkpoints")
        p.add_argument("--shallow", action="store_true", help="shallow tier: 300-word card, no calculations; scored separately")
        p.add_argument("--deep", action="store_true", help="deep tier: 2000-word card, lookahead 8 wide and 4096 positions; scored separately")
        p.add_argument("--quick", action="store_true", help="small CUSTOM integration check; not the default benchmark score")
        p.set_defaults(func=evaluate_targets)
    p = sub.add_parser("build", help="write a playing card, learning guide, illustrated examples and execution contract")
    p.add_argument("target"); p.add_argument("--out", "--workspace", type=Path, default=Path("runs/v1_6/guide"))
    p.set_defaults(func=lambda a: print(json.dumps(guide.build(require_policy(a.target), a.out), indent=2)))
    p = sub.add_parser("validate", help="validate the typed procedure and playing-card length")
    p.add_argument("target")
    def validate(a):
        policy = require_policy(a.target); size = guide.complexity(policy)
        if size["guide_words"] > DEFAULTS.guide_words: raise ValueError("playing card exceeds word limit")
        print(json.dumps({"valid": True, **size}, indent=2))
    p.set_defaults(func=validate)
    p = sub.add_parser("schema", help="emit the v1.6 constitution schema")
    p.add_argument("--out", type=Path)
    p.set_defaults(func=lambda a: write_json(a.out, Constitution.model_json_schema()) if a.out else print(json.dumps(Constitution.model_json_schema(), indent=2)))
    p = sub.add_parser("trace", help="show the chosen rule, calculation and work on one position")
    p.add_argument("target"); p.add_argument("--fen", default=chess.STARTING_FEN); p.add_argument("--moves", nargs="*", default=[]); p.add_argument("--out", type=Path)
    def trace(a):
        board = chess.Board(a.fen)
        for move in a.moves: board.push_uci(move)
        result = Interpreter(require_policy(a.target)).decide(board).to_dict()
        if a.out: write_json(a.out, seal(result))
        if a.output_format == "json": print(json.dumps(result, indent=2))
        else:
            print(f"{result['move']} — {result['rule']} ({result['status']})\nWork: {result['effort']['spent']}; imagined positions: {result['effort']['imagined_positions']}")
            if result["calculation"]: print(json.dumps(result["calculation"], indent=2))
    p.set_defaults(func=trace)
    p = sub.add_parser("vocabulary", help="read the shared concepts and their recognition procedures")
    p.add_argument("concept", nargs="?")
    def vocabulary(a):
        if a.concept and a.concept not in CATALOG: raise ValueError("unknown concept")
        items = {a.concept: CATALOG[a.concept]} if a.concept else CATALOG
        if a.output_format == "json": print(json.dumps(items, indent=2))
        else:
            for name, item in items.items(): print(f"{name}: {item['title']}\n  {item['procedure']}" + (f"\n  {item['caution']}" if item["caution"] else ""))
    p.set_defaults(func=vocabulary)
    p = sub.add_parser("models", help="list currently available model IDs; no API key needed")
    p.add_argument("query", nargs="?", default="")
    def models(a):
        gateway = Gateway()
        try:
            rows = [{"id": m["id"], "name": m["name"]} for m in gateway.models() if a.query.lower() in (m["id"] + m["name"]).lower()]
            print(json.dumps(rows, indent=2) if a.output_format == "json" else "\n".join(r["id"] for r in rows))
        finally: gateway.close()
    p.set_defaults(func=models)
    p = sub.add_parser("doctor", help="validate the local protocol and provider capabilities without paid requests")
    p.add_argument("models", nargs="*")
    def doctor(a):
        fixtures.validate_splits()
        gateway = Gateway()
        try:
            rows = []
            for target in a.models:
                try:
                    plan = gateway.preflight(target)
                    rows.append({k: plan[k] for k in ("model", "provider_tag", "reasoning", "repair_reasoning", "temperature", "send_seed", "output_mode")})
                except ProviderError as exc: rows.append({"model": target, "error": str(exc)})
            print(json.dumps({"version": "1.6", "api_key_configured": bool(gateway.api_key), "local_protocol": "valid",
                              "external_engine_required": False, "providers": rows}, indent=2))
            return int(any("error" in r for r in rows))
        finally: gateway.close()
    p.set_defaults(func=doctor)
    p = sub.add_parser("study", help="prepare a learning/transfer pilot or analyse actual participant observations")
    study_commands = p.add_subparsers(dest="study_command", required=True)
    prepare = study_commands.add_parser("prepare")
    prepare.add_argument("target")
    prepare.add_argument("--participants", type=int, default=18)
    prepare.add_argument("--out", type=Path, default=Path("runs/v1_6/study"))
    prepare.set_defaults(func=lambda a: print(json.dumps(study.prepare(require_policy(a.target), a.out, a.participants), indent=2)))
    analyse = study_commands.add_parser("analyse", aliases=["analyze"])
    analyse.add_argument("directory", type=Path)
    analyse.add_argument("observations", type=Path)
    analyse.add_argument("--out", type=Path)
    def analyse_study(a):
        report = study.analyse(a.directory, a.observations)
        if a.out: write_json(a.out, seal(report))
        print(json.dumps(report, indent=2))
    analyse.set_defaults(func=analyse_study)
    p = sub.add_parser("leaderboard", help="read saved comparisons, separated by protocol")
    p.add_argument("--out", "--runs-dir", type=Path, default=Path("runs/v1_6"))
    def leaderboard(a):
        reports = [read_sealed(p) for p in sorted(a.out.rglob("comparison.json"))]
        reports = [r for r in reports if r.get("version") == "1.6"]
        if a.output_format == "json": print(json.dumps(reports, indent=2))
        else:
            if not reports: print("No v1.6 comparisons found.")
            for report in reports: print(render_summary(report) + "\n")
    p.set_defaults(func=leaderboard)
    args = parser.parse_args(argv)
    try:
        if args.command == "compare" and not (args.targets or args.models): parser.error("compare requires at least one model ID or constitution")
        result = args.func(args)
        return result if type(result) is int else 0
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"chessbench: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
