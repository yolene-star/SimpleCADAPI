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


def test_live_delivery_pair():
    import hashlib
    folder = Path("docs/evidence/linkage/live")
    info = json.loads((folder / "report.json").read_text("utf8"))
    assert info["same_thread"] and len(info["turns"]) == 2
    for name, row in zip(("before", "after"), info["turns"]):
        assert 0 < len(row["usage"]) == row["attempts"] <= 32
        assert not row["missing_usage"]
        assert sum(u["total_tokens"] for u in row["usage"]) == row["known_tokens"]["total_tokens"]
        for path, digest in row["files"].items():
            assert hashlib.sha256((folder / name / path).read_bytes()).hexdigest() == digest
        step = folder / name / "model.step"
        assert hashlib.sha256(step.read_bytes()).hexdigest() == row["delivery"]["step_sha256"]
        assert check_linkage(step, name) == row["differences_mm3"]
