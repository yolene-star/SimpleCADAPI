"""Guard the same file mapping used by git archive, without a checkout dependency."""

import pytest

from tools.package_course import check_files


def test_reject_incomplete_archive():
    with pytest.raises(ValueError, match="Missing"):
        check_files({"REVISION.txt": b"a" * 40})


def test_private_workspace_rejected():
    with pytest.raises(ValueError, match="private"):
        check_files({"workspace/.sca-editor/chat.db": b""})


def test_retest_keeps_negative_examples_and_all_six_trials():
    import json
    from pathlib import Path

    from tools.package_course import check_deliveries

    base = "docs/evidence/infra"
    key = base + "/trials.json"
    rows = [r for r in json.loads(Path(key).read_bytes()) if r["case"] == "ucp"]
    files = {key: json.dumps(rows).encode()}
    for row in rows:
        if row["delivered"]:
            step = base + "/" + row["trial"] + ".step"
            files[step] = Path(step).read_bytes()
    check_deliveries(files, base, ("ucp",))
    files[step] = b"wrong"
    with pytest.raises(ValueError, match="Invalid trial"):
        check_deliveries(files, base, ("ucp",))
    files[key] = json.dumps(rows[1:]).encode()
    with pytest.raises(ValueError, match="missing trial"):
        check_deliveries(files, base, ("ucp",))
