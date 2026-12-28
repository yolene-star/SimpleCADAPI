"""Package committed course files and a per-file checksum list without local workspaces."""

import hashlib
import io
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INCLUDE = (
    "LICENSE",
    "README.md",
    "README.zh-CN.md",
    "pyproject.toml",
    "skillproj.toml",
    "docs/skill",
    "docs/skill-design.md",
    "src",
    "editor-web",
    "examples/four_bar_linkage",
    "examples/flange_plate",
    "tools/bench-deepseek.ps1",
    "tools/bench_flange.py",
    "tools/bench_suite.py",
    "tools/bench_linkage.py",
    "tools/bench_linkage_poses.py",
    "tools/bench_repair.py",
    "tools/check_linkage_repair.py",
    "tools/report_flange.py",
    "tools/check_submission.py",
    "tools/model-worker",
    "tools/sca-local.ps1",
    "tools/start-local-modeling.ps1",
    "tools/check_local.py",
    "docs/submission",
    "docs/evidence",
    "docs/model-acceptance.zh-CN.md",
    "docs/design-history.zh-CN.md",
    "test/test_live_flange_archive.py",
    "test/test_submission_config.py",
    "test/test_bench_suite.py",
    "test/test_plate_requirements.py",
    "test/test_model_acceptance.py",
    "test/test_modeling_skill.py",
    "test/test_model_worker.py",
    "test/test_projection_aliases.py",
    "test/test_notebook_runtime.py",
    "test/test_linkage_poses.py",
)


def package():
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    output = ROOT / "output" / f"project3-{revision[:8]}.zip"
    output.parent.mkdir(exist_ok=True)
    data = subprocess.check_output(
        ["git", "archive", "--format=zip", revision, "--", *INCLUDE], cwd=ROOT
    )
    with (
        zipfile.ZipFile(io.BytesIO(data)) as source,
        zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as dest,
    ):
        files = {
            entry.filename: source.read(entry)
            for entry in source.infolist()
            if not entry.is_dir()
        }
        files["REVISION.txt"] = (revision + "\n").encode()
        for required in (
            "skillproj.toml",
            "docs/skill/SKILL.md",
            "src/simplecadapi/editor/modeling_skill.py",
            "docs/submission/flange/model.step",
            "docs/submission/flange/flange.py",
            "docs/submission/demonstration.webm",
            "docs/submission/agent.json",
            "docs/submission/agent-manifest.json",
            "docs/submission/agent-current.json",
        ):
            if required not in files:
                raise ValueError(f"Missing {required}")
        manifest = []
        for name, content in sorted(files.items()):
            if any(
                part in {".env", ".sca-editor", "node_modules", ".git"}
                for part in Path(name).parts
            ):
                raise ValueError(f"Unexpected private path: {name}")
            dest.writestr(name, content)
            manifest.append(f"{hashlib.sha256(content).hexdigest()}  {name}\n")
        dest.writestr("SHA256SUMS.txt", "".join(manifest))
    with zipfile.ZipFile(output) as archive:
        for line in archive.read("SHA256SUMS.txt").decode().splitlines():
            expected, name = line.split("  ", 1)
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError(name)
    print(output, len(files), hashlib.sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    package()
