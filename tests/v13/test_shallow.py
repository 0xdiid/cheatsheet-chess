import pytest

from chessbench.v13 import guide
from chessbench.v13.baselines import baseline
from chessbench.v13.config import DEEP, DEFAULTS, SHALLOW


def test_shallow_tier_admits_principles_and_rejects_calculation():
    principles, reference = baseline("principles"), baseline("reference")
    guide.check_limits(principles, guide.complexity(principles, SHALLOW), SHALLOW)
    with pytest.raises(ValueError):
        guide.check_limits(reference, guide.complexity(reference, SHALLOW), SHALLOW)


def test_wide_calculation_only_fits_the_deep_tier():
    wide = baseline("reference")
    wide.calculations[0].width, wide.calculations[0].positions = 8, 4096
    guide.check_limits(wide, guide.complexity(wide, DEEP), DEEP)
    with pytest.raises(ValueError):
        guide.check_limits(wide, guide.complexity(wide, DEFAULTS), DEFAULTS)
