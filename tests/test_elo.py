from chessbench.scoring.elo import expected_score, performance_rating


def test_all_draws_equals_opponent():
    rating, note = performance_rating([(1500, 0.5)] * 10)
    assert abs(rating - 1500) < 1
    assert note == ""


def test_mixed_ladder():
    # beats a 400, loses to a 1600: rating lands between them
    rating, _ = performance_rating([(400, 1), (1600, 0)])
    assert 400 < rating < 1600
    assert abs(rating - 1000) < 1  # symmetric case


def test_all_losses_clamped_to_floor():
    rating, note = performance_rating([(400, 0), (1600, 0)])
    assert rating == 400 - 800
    assert "floor" in note


def test_all_wins_clamped_to_ceiling():
    rating, note = performance_rating([(400, 1), (1600, 1)])
    assert rating == 1600 + 800
    assert "ceiling" in note


def test_expected_score_sanity():
    assert abs(expected_score(1500, 1500) - 0.5) < 1e-9
    assert expected_score(1900, 1500) > 0.9
