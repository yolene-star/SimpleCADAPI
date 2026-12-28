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


def test_package_rejects_changed_autonomous_plate_source():
    from pathlib import Path

    from tools.package_course import check_deliveries

    base = "docs/evidence/image-pair/retest"
    paths = [p for p in Path(base).rglob("*") if p.is_file()]
    paths.extend(Path("docs/evidence/image-pair").glob("*.png"))
    files = {p.as_posix(): p.read_bytes() for p in paths}
    check_deliveries(files, base, ())
    files[base + "/plate-A/plate.py"] = files[base + "/plate-B/plate.py"]
    with pytest.raises(ValueError, match="Invalid source"):
        check_deliveries(files, base, ())
