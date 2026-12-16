"""Reuse atomic, sealed records, with a distinct v1.5 protocol identity."""

from ..v1.records import (digest, file_hash, freeze_manifest, interval, percentile,
                          read_sealed, seal, verify_source, write_json, SourceDrift)
from ..v1.records import environment as previous_environment
from . import VERSION, VOCABULARY_VERSION


def environment():
    from .vocabulary import CATALOG
    return {**previous_environment(), "benchmark_version": VERSION,
            "primitives_version": VERSION, "vocabulary_version": VOCABULARY_VERSION,
            "vocabulary_sha256": digest(CATALOG)}
