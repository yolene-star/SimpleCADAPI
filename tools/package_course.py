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
    "img/flange-comparison.png",
    "img/star-lamp-exploded.png",
    "docs/isolated-drafts.zh-CN.md",
    "docs/assembly-patterns.zh-CN.md",
    "pyproject.toml",
    "skillproj.toml",
    "docs/skill",
    "docs/skill-design.md",
    "src",
    "editor-web",
    "examples/four_bar_linkage",
    "examples/flange_plate",
    "examples/star_lamp",
    "examples/industrial_gantry",
    "test/test_history_api.py",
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
    "tools/bench_cad_pairs.py",
    "tools/review_cad_pairs.py",
    "test/test_assembly_guidance.py",
    "test/test_assembly_progress.py",
    "test/test_agent_preflight.py",
    "test/test_probe_budget.py",
    "test/test_assembly_delivery.py",
    "test/test_sketch_feedback.py",
    "test/test_industrial_recovery.py",
    "test/test_agent_final_turn.py",
    "test/test_provider_stream.py",
    "test/test_stream_recovery.py",
    "test/test_agent_usage.py",
    "test/test_shaft_drawing.py",
    "test/test_verified_snapshots.py",
    "test/test_isolated_drafts.py",
    "test/test_cad_pairs.py",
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


def check_deliveries(files, folder, cases):
    rows = json.loads(files[folder + "/trials.json"])
    names = (
        {
            f"{case}-{pair}-{arm}"
            for case in cases
            for pair in (1, 2, 3)
            for arm in (0, 1)
        }
        if cases
        else {"plate-A", "plate-B"}
    )
    if len(rows) != len(names) or {row["trial"] for row in rows} != names:
        raise ValueError("Duplicate or missing trial")
    for row in rows:
        name = row["trial"]
        prefix = f"{folder}/{name}"
        step = prefix + ".step"
        checkpoint = prefix + ".checkpoint.step"
        if (checkpoint in files or row.get("checkpoint_sha256")) and (
            row["delivered"]
            or checkpoint not in files
            or hashlib.sha256(files[checkpoint]).hexdigest()
            != row.get("checkpoint_sha256")
        ):
            raise ValueError("Invalid checkpoint")
        if not row["delivered"]:
            if step in files or row["verified"]:
                raise ValueError(f"Unexpected STEP for {name}")
            continue
        if (
            step not in files
            or hashlib.sha256(files[step]).hexdigest() != row["step_sha256"]
        ):
            raise ValueError(f"Invalid trial file {step}")
        if not cases:
            image = f"docs/evidence/image-pair/{name[-1]}.png"
            if hashlib.sha256(files[image]).hexdigest() != row["detection"]["sha256"]:
                raise ValueError(f"Unrelated drawing for {name}")
            if row["entry"] not in row["files"]:
                raise ValueError("Missing plate entry")
            for path, digest in row["files"].items():
                key = prefix + "/" + path
                if key not in files or hashlib.sha256(files[key]).hexdigest() != digest:
                    raise ValueError(f"Invalid source file {key}")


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
        "src/simplecadapi/editor/assembly_guidance.py",
        "tools/bench_cad_pairs.py",
        "tools/review_cad_pairs.py",
        "docs/evidence/infra/retest/trials.json",
        "docs/evidence/infra/preflight/trials.json",
        "docs/evidence/infra/preflight/README.md",
        "docs/evidence/infra/recovery/trials.json",
        "docs/evidence/infra/recovery/README.md",
        "docs/evidence/infra/recovery/closeout.md",
        "docs/evidence/infra/auto-delivery/README.md",
        "docs/evidence/infra/auto-delivery/trials.json",
        "docs/evidence/infra/auto-delivery/stream-recovery.md",
        "docs/evidence/infra/stream-retest/README.md",
        "docs/evidence/infra/stream-retest/trials.json",
        "docs/evidence/image-pair/live/trials.json",
        "docs/evidence/image-pair/retest/trials.json",
        "docs/evidence/image-pair/retest/README.md",
        "docs/evidence/image-pair/live/README.md",
        "docs/evidence/infra/retest/README.md",
        "docs/evidence/image-pair/guided/results.json",
        "docs/evidence/image-pair/results.json",
        "tools/compare_infra.py",
        "tools/bench_image_plate.py",
        "docs/submission/agent.json",
        "docs/submission/agent-manifest.json",
        "docs/submission/agent-current.json",
    ):
        if required not in files:
            raise ValueError(f"Missing {required}")
    for variant in ("", "guided/"):
        root = "docs/evidence/image-pair/"
        rows = json.loads(files[root + variant + "results.json"])["cases"]
        if [r["image"] for r in rows] != ["A", "B"]:
            raise ValueError("Expected two drawings")
        for row in rows:
            base = root + variant + row["image"]
            if base + ".py" not in files:
                raise ValueError("Missing notebook")
            for path, expected in (
                (base + ".step", row["step_sha256"]),
                (root + row["image"] + ".png", row["detection"]["sha256"]),
            ):
                if hashlib.sha256(files[path]).hexdigest() != expected:
                    raise ValueError(f"Invalid plate file {path}")
    check_deliveries(files, "docs/evidence/infra", ("hsr", "ucp"))
    check_deliveries(files, "docs/evidence/infra/retest", ("ucp",))
    check_deliveries(files, "docs/evidence/infra/preflight", ("ucp",))
    check_deliveries(files, "docs/evidence/infra/recovery", ("ucp",))
    check_deliveries(files, "docs/evidence/infra/auto-delivery", ("ucp",))
    check_deliveries(files, "docs/evidence/infra/stream-retest", ("ucp",))
    check_deliveries(files, "docs/evidence/image-pair/live", ())
    check_deliveries(files, "docs/evidence/image-pair/retest", ())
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
