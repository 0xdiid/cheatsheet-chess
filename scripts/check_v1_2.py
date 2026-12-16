"""Offline authoring integration using explicitly synthetic provider responses.

Runs the three prepared pilot candidates through actual development feedback,
incumbent selection, checkpoint resume, and a separate final game/position test.
No model endpoint is called and no human observations are created.
"""

import argparse
import copy
from pathlib import Path

from chessbench.v1 import author, benchmark
from chessbench.v1.config import load_authoring_data, load_settings
from chessbench.v1.datasets import load_suite, check_splits
from chessbench.v1.policy import load_policy, Policy
from chessbench.v1.records import read_sealed, write_json, seal, environment, freeze_manifest, file_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--engine", default="stockfish")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    config = root / "examples/v1-smoke.toml"
    cfg, data = load_settings(config), load_authoring_data(config)
    for opponent in cfg.opponents:
        if opponent.kind == "stockfish":
            opponent.engine = args.engine
    dev, final = load_suite(data["dev_suite"]), load_suite(data["test_suite"])
    check_splits(dev, final)
    candidates = read_sealed(root / "examples/pilot/candidates.json")["candidates"]
    policies = [load_policy(root / "examples/pilot" / entry["candidate"]) for entry in candidates]
    freeze_manifest(args.out, {"environment": environment(), "kind": "offline-authoring-integration",
                               "script_sha256": file_hash(Path(__file__)),
                               "candidates": candidates, "settings": cfg.model_dump()})
    calls = []

    def transport(request):
        calls.append(copy.deepcopy(request))
        return {"model": "fixture/local-response", "provider": "local-test-transport",
                "choices": [{"finish_reason": "stop", "message": {"content": policies[len(calls) - 1].model_dump_json()}}]}

    print("Authoring with three fixture responses and real public feedback (no API requests)", flush=True)
    options = {"dev_suite": dev, "dev_labels": read_sealed(data["dev_labels"]), "transport": transport}
    session_path = args.out / "author/session.json"
    session = author.generate("fixture/local-response", cfg, session_path, **options)
    assert session["status"] == "valid"
    assert len(calls) in (0, 3)  # Zero when rerunning the same saved integration.
    assert session["protocol_compliant"] is None  # Synthetic response has no provider token accounting.
    assert author.generate("fixture/local-response", cfg, session_path, **options) == session
    assert len(calls) in (0, 3)
    assert all("games" in a["feedback"] for a in session["attempts"])
    print(f"Retained round {session['selected_cycle']}; evaluating separate final games and eight positions", flush=True)
    report = benchmark.run(Policy.model_validate(session["constitution"]), cfg, args.out / "evaluation",
                           suite=final, labels=read_sealed(data["test_labels"]),
                           provenance={"author": "offline fixture transport; not a live model", "observation_kind": "synthetic"})
    assert report["probe"]["positions"] == 8
    summary = seal({"environment": environment(), "live_model_requests": 0, "human_observations": 0,
                    "synthetic_responses": len(session["attempts"]), "selected_cycle": session["selected_cycle"],
                    "pilot_candidates": [{"candidate": entry["candidate"], "outcome": attempt["outcome"],
                                           "feedback": attempt["feedback"]} for entry, attempt in zip(candidates, session["attempts"])],
                    "final_strength": report["strength"], "final_probe": report["probe"]["accuracy"],
                    "final_test_positions": report["probe"]["positions"],
                    "purpose": "Integration checks and pilot-fixture diagnostics only; no model ranking or human benefit claim"})
    write_json(args.out / "summary.json", summary)
    print(f"Saved {args.out / 'summary.json'}", flush=True)


if __name__ == "__main__":
    main()
