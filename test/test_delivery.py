"""End-to-end CLI delivery with real B-reps and frozen editor parameters."""

import json
import shutil
import zipfile
from pathlib import Path

import pytest

from simplecadapi.cli import run
from simplecadapi.runtime.config import read_notebook_config
from simplecadapi.runtime.params import saved_params_file, write_saved_params
from simplecadapi.versioning.geometry import check
from simplecadapi.versioning.store import Store, digest

EXAMPLES = Path(__file__).parents[1] / "examples"


def save(root, name, sources, params):
    book = name + ".py"
    for filename in sources:
        shutil.copyfile(EXAMPLES / name / filename, root / filename)
    config = read_notebook_config(root / book)
    if params:
        write_saved_params(config, params)
        sources.append(saved_params_file(config).relative_to(root).as_posix())
    files = {p: (root / p).read_bytes() for p in sources}
    check(root / book, root / "preview")
    store = Store(root, book)
    key = store.capture(
        files, params, "sig", (root / "preview/model.scapreview").read_bytes()
    )
    archive = root / "delivery.zip"
    result, code, _ = run(
        [
            "version",
            "deliver",
            key,
            "--workspace",
            str(root),
            "--notebook",
            book,
            "--out",
            str(archive),
        ]
    )
    assert code == 0 and result["revision"] == key
    return archive


def test_editor_override_and_stale_step(tmp_path):
    name = "flange_plate"
    book = name + ".py"
    archive = save(tmp_path, name, [book], {"BOLT_PCD": 82.0})
    result, code, _ = run(["version", "verify", str(archive)])
    assert code == 0 and result["report"]["delivery"]["solid_count"] == 1
    with zipfile.ZipFile(archive) as z:
        payload = {n: z.read(n) for n in z.namelist()}
    manifest = json.loads(payload["manifest.json"])
    assert manifest["params"] == {"BOLT_PCD": 82.0}
    assert any(n.endswith("/params.json") for n in payload)
    write_saved_params(read_notebook_config(tmp_path / book), {})
    old = check(tmp_path / book, tmp_path / "old")
    assert old["volume"] == pytest.approx(result["report"]["volume"])
    payload["model.step"] = (tmp_path / "old/model.step").read_bytes()
    for update in (False, True):
        if update:
            manifest["step_sha256"] = digest(payload["model.step"])
            payload["manifest.json"] = json.dumps(manifest).encode()
        with zipfile.ZipFile(archive, "w") as z:
            for n, data in payload.items():
                z.writestr(n, data)
        with pytest.raises(ValueError, match="cylindrical" if update else "checksum"):
            run(["version", "verify", str(archive)])


def test_multifile_assembly(tmp_path):
    name = "four_bar_linkage"
    archive = save(
        tmp_path,
        name,
        [name + ".py", "link_bar.py", "pivot_bolt.py", "dimensions.py"],
        {},
    )
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    package = isolated / archive.name
    shutil.copyfile(archive, package)
    result, code, _ = run(["version", "verify", str(package)])
    assert code == 0 and result["report"]["delivery"]["solid_count"] == 8
