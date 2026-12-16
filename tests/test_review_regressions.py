import json

import pytest

from chessbench.schema import Constitution
from chessbench.scoring.referee import BotProcess


def test_single_oversized_rule_cannot_bypass_word_budget():
    c = Constitution(name="oversized", rules=[{"statement": "word " * 1200}])
    with pytest.raises(ValueError, match="exceeding"):
        c.apply_word_budget(1000)
    assert c.length_metrics().words == 1200


def test_legacy_context_protocol_transports_history(tmp_path):
    (tmp_path / "bot.py").write_text(
        "def choose_move(fen): return None\n"
        "def choose_move_with_context(context):\n"
        "    assert context['moves'] == ['e2e4']\n"
        "    assert context['game_id'] == 'one'\n"
        "    return 'e7e5'\n")
    with BotProcess(tmp_path) as bot:
        move, reason = bot.choose("unused", moves=["e2e4"], game_id="one")
    assert (move, reason) == ("e7e5", None)
