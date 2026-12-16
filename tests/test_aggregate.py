import json
from pathlib import Path

from chessbench.leaderboard import entry_from_aggregate
from chessbench.config import Config
from chessbench.pipeline import run_trials
from chessbench.schema import Constitution, FallbackCounts, GameRecord
from chessbench.scoring.aggregate import aggregate_reports
from chessbench.scoring.score import compile_report

SAMPLE = Path(__file__).parent.parent / "examples" / "sample_constitution.json"


def _report(result=1.0, no_rule=0, constitution=True):
    games = [GameRecord(
        opponent="x", opponent_elo=800.0, bot_color="white", result=result,
        termination="checkmate", plies=40, bot_moves=20,
        fallbacks=FallbackCounts(no_rule=no_rule),
    )]
    c = Constitution.model_validate(json.loads(SAMPLE.read_text())) if constitution else None
    return compile_report(games, None, constitution=c)


def test_mean_and_spread_across_trials():
    reports = [_report(result=0.5), _report(result=0.5, no_rule=20)]
    agg = aggregate_reports(reports, requested_trials=2)
    assert agg.trials == 2
    assert agg.rating.mean == 800.0
    assert agg.rating.stdev == 0.0
    # one clean trial, one all-random trial: quality is the midpoint of 100 and 60
    assert agg.quality_score.mean == 80.0
    assert agg.quality_score.stdev > 0
    assert agg.quality_score.min == 60.0 and agg.quality_score.max == 100.0
    assert agg.fallback_rate.mean == 0.5
    assert agg.words.n == 2


def test_single_trial_has_zero_spread():
    agg = aggregate_reports([_report()], requested_trials=1)
    assert agg.trials == 1
    assert agg.rating.stdev == 0.0
    assert agg.composite_score.mean == agg.composite_score.values[0]


def test_length_stats_skip_unparsed_trials():
    agg = aggregate_reports([_report(), _report(constitution=False)])
    assert agg.trials == 2
    assert agg.words.n == 1
    assert agg.rating.n == 2


def test_rating_note_counts_clamped_trials():
    clamped = [_report(result=1.0), _report(result=0.5)]
    agg = aggregate_reports(clamped)
    assert "1/2 trials" in agg.rating_note


def test_run_trials_seeds_and_writes_aggregate(tmp_path):
    seen = []

    def trial(trial_dir: Path, seed: int):
        seen.append((trial_dir.name, seed))
        report = _report()
        trial_dir.mkdir(parents=True, exist_ok=True)
        (trial_dir / "report.json").write_text(report.model_dump_json())
        return report

    agg = run_trials(3, tmp_path / "run", trial, seed=7, log=lambda *a: None)
    assert seen == [("trial-01", 7), ("trial-02", 8), ("trial-03", 9)]
    assert agg.trials == 3
    assert json.loads((tmp_path / "run" / "aggregate.json").read_text())["trials"] == 3


def test_run_trials_reuses_completed_trials_and_force_wipes(tmp_path):
    workdir = tmp_path / "run"
    calls = []

    def trial(trial_dir: Path, seed: int):
        calls.append(seed)
        report = _report()
        trial_dir.mkdir(parents=True, exist_ok=True)
        (trial_dir / "report.json").write_text(report.model_dump_json())
        (trial_dir / "marker.txt").write_text("first pass")
        return report

    run_trials(2, workdir, trial, log=lambda *a: None)
    assert calls == [0, 1]

    # growing n reuses the finished trials and only runs the new one
    run_trials(3, workdir, trial, log=lambda *a: None)
    assert calls == [0, 1, 2]
    assert (workdir / "trial-01" / "marker.txt").exists()

    run_trials(1, workdir, trial, force=True, log=lambda *a: None)
    assert calls == [0, 1, 2, 0]
    assert not (workdir / "trial-02").exists()


def test_run_trials_survives_a_failing_trial(tmp_path):
    def trial(trial_dir: Path, seed: int):
        if seed == 0:
            raise RuntimeError("api exploded")
        report = _report()
        trial_dir.mkdir(parents=True, exist_ok=True)
        (trial_dir / "report.json").write_text(report.model_dump_json())
        return report

    agg = run_trials(2, tmp_path / "run", trial, log=lambda *a: None)
    assert agg.trials == 1
    assert agg.failed_trials == 1
    assert "api exploded" in agg.errors[0]


def test_leaderboard_entry_from_aggregate_carries_spread(tmp_path):
    agg = aggregate_reports([_report(result=0.5), _report(result=0.5, no_rule=20)])
    entry = entry_from_aggregate(
        agg, model="m", mode="single", cycles=1, seed=0, cfg=Config(), workdir=tmp_path,
    )
    assert entry.trials == 2
    assert entry.quality_score == 80.0
    assert entry.quality_stdev > 0
    assert entry.words is not None and entry.words > 0

