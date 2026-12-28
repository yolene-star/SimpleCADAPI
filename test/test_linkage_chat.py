import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.bench_linkage_chat import check_linkage, check_after


def test_four_bar_reference(tmp_path):
    root = Path("docs/evidence/linkage")
    with ZipFile(root / "linkage-step.zip") as z:
        step = Path(z.extract("after.step", tmp_path))
        check_linkage(step, "after")
        with pytest.raises(ValueError):
            check_linkage(step, "before")
    data = json.loads((root / "after.json").read_text("utf8"))
    check_after(data)
    data["links"]["ground"]["ends"]["a"]["bore"] = 4.1
    with pytest.raises(ValueError):
        check_after(data)
