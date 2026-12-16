"""Exercise v1 with real Stockfish and explicitly synthetic fixtures.

Run with: uv run python scripts/smoke_v1.py --out runs/v1/validation
This checks the workflow; it is not a model ranking or human study.
"""

import argparse
import json
from pathlib import Path

from chessbench.v1 import benchmark, datasets, labels, study
from chessbench.v1.config import load_settings
from chessbench.v1.policy import load_policy
from chessbench.v1.records import environment, file_hash, freeze_manifest, seal, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine", default="stockfish")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    cfg = load_settings(root / "examples/v1-smoke.toml")
    for opponent in cfg.opponents:
        if opponent.kind == "stockfish":
            opponent.engine = args.engine
    fixture = root / "examples/data/synthetic/development.json"
    suite = datasets.load_suite(fixture)
    datasets.check_splits(suite, datasets.load_suite(root / "examples/data/synthetic/test.json"))
    freeze_manifest(args.out, {"kind": "synthetic-integration-check", "environment": environment(),
                               "script_sha256": file_hash(Path(__file__)), "settings": cfg.model_dump(),
                               "fixture_sha256": file_hash(fixture), "engine": args.engine})
    print("Freezing real Stockfish labels for 32 synthetic positions", flush=True)
    lab = labels.label_suite(suite, args.engine, out=args.out / "development.labels.json",
                             nodes=20000, verify_nodes=40000)
    reports = {}
    for name in ("material", "four_candidates", "ordered_rules", "pawn_shelter"):
        policy = load_policy(root / f"examples/v1/{name}.json")
        print(f"Playing 12 paired-color games and probing {name}", flush=True)
        report = benchmark.run(policy, cfg, args.out / "baselines" / name,
                               suite=suite, labels=lab)
        reports[name] = {"strength": report["strength"], "execution": report["execution"],
                         "diagnostic_accuracy": report["probe"]["accuracy"],
                         "guide_words": report["complexity"]["guide_words"]}
    policy = load_policy(root / "examples/v1/four_candidates.json")
    print("Checking 18 budget/cost scenarios", flush=True)
    scenarios = []
    for budget in (500, 1500, 3000):
        for profile in ("base", "arithmetic", "comparison", "attack", "memory", "imagine"):
            costs = dict(cfg.costs)
            if profile != "base":
                costs[profile] *= 2
            variant = cfg.model_copy(update={"effort_budget": budget, "costs": costs,
                                              "tier": f"guide{cfg.word_budget}-work{budget}-{profile}"})
            result = benchmark.probe(policy, suite, variant, lab)
            assert all(r["effort"]["spent"] <= budget for r in result["rows"])
            write_json(args.out / "sensitivity" / f"{budget}-{profile}.json", result)
            scenarios.append({"budget": budget, "profile": profile,
                              "accuracy": result["accuracy"]["mean"], "execution": result["execution"]})
    print("Preparing example participant packets; no human observations supplied", flush=True)
    chosen, seen = [], set()
    for position in suite.positions:
        if position.source_game not in seen and len(chosen) < 6:
            chosen.append(position)
            seen.add(position.source_game)
    study_suite = datasets.Suite(split="development", source_kind="synthetic", positions=chosen,
                                provenance={"purpose": "packet demonstration only", "parent": str(fixture)})
    write_json(args.out / "study-suite.json", study_suite.model_dump())
    study_labels = labels.label_suite(study_suite, args.engine, out=args.out / "study.labels.json",
                                      nodes=20000, verify_nodes=40000)
    participants = [study.Participant.model_validate(p) for p in json.loads(
        (root / "examples/study/participants.template.json").read_text())]
    manifest = study.prepare(policy, study_suite, participants, cfg, args.out / "example-pilot",
                             labels=study_labels)
    empty = study.Responses(study_fingerprint=manifest["fingerprint"], observation_kind="synthetic")
    observed = study.analyse(args.out / "example-pilot", empty)
    assert observed["usability_status"] == "not_measured"
    write_json(args.out / "example-pilot" / "no-observations.json", observed)
    write_json(args.out / "leaderboard.json", benchmark.leaderboard(args.out / "baselines"))
    summary = seal({"purpose": "Integration checks only: synthetic data and hand-authored fixtures",
                    "environment": environment(), "baselines": reports, "sensitivity": scenarios,
                    "human_observations": 0, "live_model_requests": 0,
                    "random_diagnostic_accuracy": sum(p["random_accuracy"] for p in lab["positions"].values()) / len(suite.positions),
                    "study_packet_count": len(participants), "study_positions": len(chosen)})
    write_json(args.out / "summary.json", summary)
    print(json.dumps({"reports": str(args.out), "games": 48, "labelled_positions": 32,
                      "sensitivity_scenarios": len(scenarios), "human_observations": 0}, indent=2), flush=True)


if __name__ == "__main__":
    main()
