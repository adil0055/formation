import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from formation.config import load_settings  # noqa: E402


@pytest.fixture
def settings(tmp_path):
    return load_settings(home=tmp_path, overlay=False, record=False, confirm="no", model="demo", planner_model="demo")
