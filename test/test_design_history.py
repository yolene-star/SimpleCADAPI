import pytest

from simplecadapi.versioning.store import Conflict, Store


def capture(store, body=b"x", **kw):
    return store.capture(
        {"lamp.py": body}, {"height": len(body)}, "sig", b"model", **kw
    )


def test_branch_restart_and_optimistic_locking(tmp_path):
    s = Store(tmp_path, "lamp.py")
    a = capture(s)
    assert capture(s) == a
    b = capture(s, b"new")
    with pytest.raises(Conflict):
        s.guard({"expected": a})
    s.checkout(a, "main")
    assert len(s.list()["branches"]) == 1
    c = capture(s, b"other")
    s = Store(tmp_path, "lamp.py")
    assert s.list()["current"] == c
    assert s.get(c)["parent"] == a == s.get(b)["parent"]
    assert s.head("main") == b
    assert s.files(b)["lamp.py"] == b"new"
    assert len(s.list()["versions"]) == 3
    s.rename(s.list()["branch"], "alternate")
    assert s.head("alternate") == c
    assert Store(tmp_path, "other.py").list()["versions"] == []


def test_backup_and_dedup(tmp_path):
    s = Store(tmp_path, "lamp.py")
    a = capture(s)
    d = capture(s, b"invalid syntax", kind="backup")
    assert s.list()["current"] == a
    assert s.files(d)["lamp.py"] == b"invalid syntax"
    assert capture(s) == a
    s.create("test", a)
    assert s.list()["branch"] == "test"
    with pytest.raises(Conflict):
        s.create("test", a)
    assert capture(s, b"new") != a
    assert s.head("main") == a


def test_unsafe_paths_and_missing_content(tmp_path):
    s = Store(tmp_path, "lamp.py")
    with pytest.raises(ValueError):
        s.capture({"../outside": b"bad"}, {}, "sig", b"model")
    a = capture(s)
    p = s.objects / s.get(a)["files"]["lamp.py"]
    p.write_bytes(b"corrupted")
    with pytest.raises(ValueError):
        s.files(a)


def test_automatic_selection_ignored(tmp_path):
    s = Store(tmp_path, "lamp.py")
    data = b"@app.cell\ndef _():\n    return\n"
    a = capture(s, data)
    assert (
        capture(
            s,
            data
            + b"\n@app.cell\ndef _(scad):\n    # ---- selection ----\n    selected = 1\n    return\n",
        )
        == a
    )



def test_history_reports_changed_files_against_the_direct_parent(tmp_path):
    store = Store(tmp_path, "lamp.py")
    root = store.capture({"lamp.py": b"lamp", "base.py": b"base"}, {}, "sig", b"model")
    main = store.capture({"lamp.py": b"lamp", "base.py": b"wider"}, {}, "sig", b"model")
    store.checkout(root, "main")
    fork = store.capture({"lamp.py": b"lamp", "shade.py": b"shade"}, {}, "sig", b"model")

    versions = {version["id"]: version for version in store.list()["versions"]}
    assert "changedFiles" not in versions[root]
    assert versions[main]["changedFiles"] == ["base.py"]
    assert versions[fork]["changedFiles"] == ["base.py", "shade.py"]
    assert "files" not in versions[fork]
