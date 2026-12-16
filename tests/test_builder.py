import json
import sys
from pathlib import Path

import pytest

from chessbench.config import Config
from chessbench.schema import Constitution
from chessbench.scoring.builder import BuildError, build_bot

REFERENCE_BOT = Path(__file__).parent.parent / "examples" / "reference_bot" / "bot.py"
SAMPLE = Path(__file__).parent.parent / "examples" / "sample_constitution.json"


def _fake_builder(script: str) -> list[str]:
    """A builder 'agent' that is just an inline python script run in the workspace."""
    return [sys.executable, "-c", script]


def test_build_bot_with_fake_agent(tmp_path):
    constitution = Constitution.model_validate(json.loads(SAMPLE.read_text()))
    script = (
        "import shutil, json\n"
        f"shutil.copy({str(REFERENCE_BOT)!r}, 'bot.py')\n"
        "json.dump({'implemented': ['all'], 'ignored': []}, open('build_report.json', 'w'))\n"
        "assert open('constitution.json').read()\n"
        "assert open('BUILDER_PROMPT.md').read()\n"
    )
    cfg = Config(builder_command=_fake_builder(script))
    report = build_bot(constitution, tmp_path / "ws", cfg)
    assert report is not None
    assert report.implemented == ["all"]


def test_build_bot_missing_output_fails(tmp_path):
    constitution = Constitution.model_validate(json.loads(SAMPLE.read_text()))
    cfg = Config(builder_command=_fake_builder("pass"))
    with pytest.raises(BuildError, match="did not produce bot.py"):
        build_bot(constitution, tmp_path / "ws", cfg)


def test_build_bot_broken_bot_fails_smoke_test(tmp_path):
    constitution = Constitution.model_validate(json.loads(SAMPLE.read_text()))
    script = "open('bot.py', 'w').write('def choose_move(fen):\\n    return \"zz99\"\\n')"
    cfg = Config(builder_command=_fake_builder(script))
    with pytest.raises(BuildError, match="smoke test"):
        build_bot(constitution, tmp_path / "ws", cfg)
