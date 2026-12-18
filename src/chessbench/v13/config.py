"""One published default protocol. Overrides are explicitly custom experiments."""

from pydantic import Field

from .policy import Strict


class Settings(Strict):
    protocol: str = "classical-constitution-1.6"
    guide_words: int = Field(default=1200, ge=100, le=4000)
    guide_free_words: int = Field(default=800, ge=100, le=4000)
    calculations: int = Field(default=4, ge=0, le=4)
    calculation_width: int = Field(default=4, ge=1, le=8)
    calculation_positions: int = Field(default=256, ge=8, le=4096)
    work_per_move: int = Field(default=60000, ge=100, le=1000000)
    imagined_positions: int = Field(default=1024, ge=8, le=16384)
    move_timeout: float = Field(default=10.0, gt=0, le=60)
    max_plies: int = Field(default=240, ge=2, le=600)
    games_per_opponent: int = Field(default=32, ge=2, le=32, multiple_of=2)
    seed: int = 1400


DEFAULTS = Settings()
# Shallow tier: a short card with no lookahead, the size of the principles baseline.
SHALLOW = Settings(protocol="classical-constitution-1.6-shallow", guide_words=300, calculations=0)
# Deep tier: a longer card and a wider, larger lookahead.
DEEP = Settings(protocol="classical-constitution-1.6-deep", guide_words=2000, guide_free_words=1600,
                calculation_width=8, calculation_positions=4096, work_per_move=400000, imagined_positions=8192)
AUTHOR_ROUNDS = 8
REPAIRS_PER_ROUND = 1
MAX_TOKENS = 16384
REPAIR_TOKENS = 8192
REASONING_TOKENS = 2048
TRIALS = 3
