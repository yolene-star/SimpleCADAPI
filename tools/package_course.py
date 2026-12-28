"""Package committed course files and a per-file checksum list without local workspaces."""

import hashlib
import io
import json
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
    "tools/check_cases.py",
    "tools/attempt_limit.py",
    "tools/bench_linkage_chat.py",
    "tools/compare_infra.py",
    "tools/bench_image_plate.py",
    "test/test_image_requirements.py",
    "tools/package_course.py",
    "docs/industrial-regression.zh-CN.md",
    "test/industrial_cases.py",
    "test/industrial_oracle.py",
    "test/test_industrial_regression.py",
    "test/test_local_features.py",
    "test/test_assembly_acceptance.py",
    "test/test_assembly_coverage.py",
    "test/test_linkage_chat.py",
    "test/test_course_cases.py",
    "test/test_course_package.py",
    "test/test_fit_requirements.py",
    "test/test_compare_infra.py",
    "test/test_attempt_limit.py",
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


def check_files(files):
    for name in files:
        if any(
            part in {".env", ".sca-editor", "node_modules", ".git"}
            for part in Path(name).parts
        ):
            raise ValueError(f"Unexpected private path: {name}")
    for required in (
        "docs/evidence/cases.json",
        "test/industrial_cases.py",
        "test/industrial_oracle.py",
        "tools/check_cases.py",
        "skillproj.toml",
        "docs/skill/SKILL.md",
        "src/simplecadapi/editor/modeling_skill.py",
        "docs/submission/flange/model.step",
        "docs/submission/flange/flange.py",
        "docs/submission/demonstration.webm",
        "docs/submission/plate-workbench.webm",
        "docs/evidence/linkage/live/report.json",
        "docs/evidence/infra/trials.json",
        "docs/evidence/infra/guidance.patch",
        "docs/evidence/image-pair/results.json",
        "tools/compare_infra.py",
        "tools/bench_image_plate.py",
        "docs/submission/agent.json",
        "docs/submission/agent-manifest.json",
        "docs/submission/agent-current.json",
    ):
        if required not in files:
            raise ValueError(f"Missing {required}")
    for row in json.loads(files["docs/evidence/image-pair/results.json"])["cases"]:
        base = "docs/evidence/image-pair/" + row["image"]
        for ext, expected in (
            (".step", row["step_sha256"]),
            (".png", row["detection"]["sha256"]),
        ):
            if hashlib.sha256(files[base + ext]).hexdigest() != expected:
                raise ValueError(f"Invalid plate file {base}{ext}")
    for row in json.loads(files["docs/evidence/infra/trials.json"]):
        name = "docs/evidence/infra/" + row["trial"] + ".step"
        if (
            row["delivered"]
            and hashlib.sha256(files[name]).hexdigest() != row["step_sha256"]
        ):
            raise ValueError(f"Invalid trial file {name}")
    cases = json.loads(files["docs/evidence/cases.json"])
    if set(cases) != {"flange", "linkage", "hsr"}:
        raise ValueError("Missing example")
    for case in cases.values():
        for item in case["files"].values():
            name = item["path"]
            if (
                name not in files
                or hashlib.sha256(files[name]).hexdigest() != item["sha256"]
            ):
                raise ValueError(f"Missing or mismatched case file: {name}")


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
        check_files(files)
        manifest = []
        for name, content in sorted(files.items()):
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
