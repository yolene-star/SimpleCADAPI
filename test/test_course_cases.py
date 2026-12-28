import json
from pathlib import Path

import pytest
from tools.check_cases import check_index


def test_three_cases_and_stale_model():
    root = Path(__file__).resolve().parents[1]
    cases = json.loads((root / "docs/evidence/cases.json").read_text("utf8"))
    check_index(root, cases)
    cases["flange"]["files"]["after_step"]["path"] = cases["flange"]["files"]["before_step"]["path"]
    with pytest.raises(ValueError, match="flange/after_step"):
        check_index(root, cases)
