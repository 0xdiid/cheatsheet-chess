"""Content-addressed experiment artifacts and grouped uncertainty estimates."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import random
import statistics
import tempfile

from . import VERSION, PRIMITIVES_VERSION


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def source_hash() -> str:
    root = Path(__file__).resolve().parents[1]
    return digest({str(p.relative_to(root)): file_hash(p) for p in sorted(root.rglob("*.py"))})


LOADED_SOURCE_SHA256 = source_hash()


class SourceDrift(RuntimeError):
    pass


def verify_source(expected: dict):
    if source_hash() != expected["source_sha256"] or LOADED_SOURCE_SHA256 != expected["source_sha256"]:
        raise SourceDrift("benchmark source changed during this process/run; restart with a new output directory; existing checkpoints are preserved")


def environment() -> dict:
    return {"benchmark_version": VERSION, "primitives_version": PRIMITIVES_VERSION, "source_sha256": source_hash(),
            "python": platform.python_version(), "platform": platform.platform(),
            "dependencies": {name: importlib.metadata.version(name) for name in ("chess", "pydantic", "httpx")}}


def write_json(path: Path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Replacing one file is atomic; a partially written trial never looks done.
    fd, tmp = tempfile.mkstemp(prefix=".chessbench-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def freeze_manifest(directory: Path, body: dict) -> dict:
    if "environment" in body:
        verify_source(body["environment"])
    manifest = {**body, "fingerprint": digest(body)}
    path = Path(directory) / "manifest.json"
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError(f"experiment mismatch at {directory}; use a new directory (existing results preserved)")
    else:
        if (Path(directory) / "report.json").exists():
            raise ValueError("cannot resume a report with no experiment manifest")
        write_json(path, manifest)
    return manifest


def seal(data: dict) -> dict:
    body = {k: v for k, v in data.items() if k != "content_sha256"}
    return {**body, "content_sha256": digest(body)}


def read_sealed(path: Path) -> dict:
    value = json.loads(Path(path).read_text())
    if seal(value)["content_sha256"] != value.get("content_sha256"):
        raise ValueError(f"artifact checksum mismatch: {path}")
    return value


def interval(rows: list[tuple[str, float]], *, seed=0, samples=1000) -> dict:
    """Mean with a percentile bootstrap over clusters, preserving their rows.

    One cluster cannot estimate between-cluster uncertainty: return no CI.
    Caller declares clusters (opening pairs, source games, or participants).
    """
    groups = {}
    for cluster, value in rows:
        groups.setdefault(cluster, []).append(float(value))
    if not rows:
        return {"mean": None, "ci95": None, "n": 0, "clusters": 0}
    result = {"mean": statistics.fmean(v for _, v in rows), "ci95": None,
              "n": len(rows), "clusters": len(groups), "method": "cluster percentile bootstrap"}
    if len(groups) < 2:
        result["ci_note"] = "fewer than two independent clusters"
        return result
    if len({v for _, v in rows}) == 1:
        result["ci_note"] = "constant observations: bootstrap would produce a misleading zero-width interval"
        return result
    rng, values = random.Random(seed), list(groups.values())
    boot = []
    for _ in range(samples):
        sample = [v for g in rng.choices(values, k=len(values)) for v in g]
        boot.append(statistics.fmean(sample))
    boot.sort()
    bounds = [boot[int(samples * .025)], boot[min(samples - 1, int(samples * .975))]]
    if bounds[0] == bounds[1]:
        result["ci_note"] = "degenerate cluster bootstrap: no informative interval"
    else:
        result["ci95"] = bounds
    return result


def percentile(values, p):
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int((len(values) - 1) * p))]
