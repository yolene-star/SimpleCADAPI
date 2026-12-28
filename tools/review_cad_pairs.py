"""Export only measured receipts, never provider text, private chat logs or drafts."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from tools.bench_cad_pairs import DRAWINGS, PAIRS, PLATE_PROMPT
from tools.compare_infra import summarize, validate_trial, verify_geometry

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence"
UCP = EVIDENCE / "infra/retest"
PLATES = EVIDENCE / "image-pair/live"
PLATE_RETEST = EVIDENCE / "image-pair/retest"


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def plate_actions(events):
    """Keep the request index and scope, omitting source, paths and error text."""
    actions = []
    request = 0
    for event in events:
        if event["event"] == "provider":
            request += 1
        if event["event"] != "tool" or event["name"] not in {
            "write_file",
            "edit_file",
            "run_model",
        }:
            continue
        args, result = event["arguments"], event["result"]
        path = args.get("path", "")
        actions.append(
            {
                "request": request,
                "tool": event["name"],
                "scope": "scratch"
                if path.startswith("scratch/")
                else "source"
                if path.endswith(".py")
                else "notes",
                "component": bool(args.get("component_only")),
                "missing_ocp": "No module named 'OCP'" in result.get("error", ""),
            }
        )
    return actions


def snapshot(raw, name, target, settings):
    from tools.bench_suite import verify_snapshot

    trial = raw / name
    meta = read(trial / "meta.json")
    result = trial / "initial"
    r = read(result / "result.json")
    events = read(result / "trace.json")["events"]
    plate = name.startswith("plate-")
    arm = 0 if plate else int(name[-1])
    if (
        meta["trial"] != name
        or meta["hints"] != str(arm)
        or any(meta[k] != v for k, v in settings.items())
    ):
        raise ValueError("Trial configuration changed")
    requests = [read(p) for p in sorted((result / "requests").glob("attempt-*.json"))]
    provider = [e for e in events if e["event"] == "provider"]
    if len(provider) != len(requests) or any(
        e.get("usage") != req.get("usage") for e, req in zip(provider, requests)
    ):
        raise ValueError("Provider trace and reserved HTTP attempts disagree")
    for req, event in zip(requests, provider, strict=True):
        req["attempt"] = event["attempt"]
    runs = []
    for event in events:
        if event.get("name") != "run_model" or event["event"] != "tool":
            continue
        resp = event["result"]
        runs.append(
            {
                "seconds": event["elapsed_s"],
                "duration_s": event["seconds"],
                "ok": bool(resp.get("ok")),
                "component": bool(event["arguments"].get("component_only")),
                "sha256": resp.get("report", {}).get("step_sha256"),
            }
        )
    ev = r.get("evidence", {})
    sha = ev.get("step_sha256")
    status = ev.get("status")
    if r["delivered"]:
        workspace = trial / "workspace"
        if not verify_snapshot(workspace, ev):
            raise ValueError("Delivery changed")
        folder = workspace / ev["directory"]
        shutil.copyfile(folder / ev["step"], target / (name + ".step"))
    accepted = r["verified"]
    failure = (
        None
        if accepted
        else (
            "geometry"
            if r["delivered"]
            else r.get("error")
            or ("limit" if r["attempts"] == settings["limit"] else "no_delivery")
        )
    )
    row = dict(
        **settings,
        trial=name,
        arm=arm,
        rev=settings["runtime"],
        **{
            k: r[k]
            for k in (
                "prompt",
                "attempts",
                "elapsed_s",
                "delivered",
                "verified",
                "tools",
                "failed_runs",
                "missing_usage",
            )
        },
        **r["known_tokens"],
        status=status,
        step_sha256=sha,
        first_valid_s=next(
            (
                run["seconds"]
                for run in runs
                if accepted
                and sha
                and run["sha256"] == sha
                and run["ok"]
                and not run["component"]
            ),
            None,
        ),
        model_s=round(sum(req["seconds"] for req in requests), 3),
        cad_s=round(sum(run["duration_s"] for run in runs), 3),
        first_whole_s=next(
            (run["seconds"] for run in runs if not run["component"]), None
        ),
        guidance_events=sum(
            e.get("name") == "read_skill" and "assembly_guidance" in e["result"]
            for e in events
        ),
        lookups=sum(e.get("name") in ("read_skill", "api_reference") for e in events),
        repairs=events[-1]["repairs"],
        retries=sum(e["attempt"] > 1 for e in provider),
        failure=failure,
        requests=requests,
        runs=runs,
    )
    if any(event.get("model") != settings["model"] for event in provider):
        raise ValueError("Provider model changed")
    if plate:
        (detection,) = [e["report"] for e in events if e["event"] == "image_plate"]
        if detection["sha256"] != meta["png_sha256"]:
            raise ValueError("Unrelated PNG")
        row.update(
            detection=detection,
            actions=plate_actions(events),
            plate_guidance_events=sum(
                e.get("name") == "read_skill" and "plate_guidance" in e["result"]
                for e in events
            ),
            checks=ev.get("checks", []),
            dimensions=r.get("dimensions"),
            holes=r.get("holes"),
        )
        if r["delivered"]:
            # Copy only the final model's Python dependencies. Review before publishing.
            files = {}
            for path in sorted(folder.rglob("*.py")):
                rel = path.relative_to(folder)
                if any(p.startswith(".") for p in rel.parts):
                    continue
                output = target / name / rel
                output.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, output)
                files[rel.as_posix()] = digest(output)
            row.update(entry=ev["entry"], files=files)
    else:
        row.update(case="ucp", pair=int(name.split("-")[1]))
    validate_receipt(row)
    return row


def validate_receipt(row):
    """Recompute retries, elapsed categories and the first full build from events."""
    validate_trial(row)
    attempts = row["requests"]
    runs = row["runs"]
    if any(not r["reserved"] or r["attempt"] < 1 for r in attempts):
        raise ValueError("Invalid request reservation")
    derived = {
        "model_s": round(sum(r["seconds"] for r in attempts), 3),
        "cad_s": round(sum(r["duration_s"] for r in runs), 3),
        "retries": sum(r["attempt"] > 1 for r in attempts),
        "first_whole_s": next((r["seconds"] for r in runs if not r["component"]), None),
        "failed_runs": sum(not r["ok"] and not r["component"] for r in runs),
    }
    if any(row[k] != v for k, v in derived.items()):
        raise ValueError("Inconsistent timings, retries or failed runs")


def export(raw, target, waves):
    settings = read(raw / "controls.json")["settings"]
    target.mkdir(parents=True, exist_ok=False)
    rows = [snapshot(raw, name, target, settings) for wave in waves for name in wave]
    (target / "trials.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False) + "\n", "utf8", newline="\n"
    )
    (target / ".gitignore").write_text("!*.step\n", "utf8", newline="\n")
    (target / ".gitattributes").write_text(
        "*.step binary -whitespace\n*.py -text whitespace=cr-at-eol\n",
        "utf8",
        newline="\n",
    )
    return rows


def _rebuild(folder, row, spec, reference):
    """Only the isolated worker may execute the archived, model-authored notebooks."""
    import tempfile

    from simplecadapi.editor import model_worker
    from tools.check_cases import compare_all

    root = (folder / row["trial"]).resolve()
    if set(model_worker.sources(root)) != set(row["files"]):
        raise ValueError("Unexpected Python source in delivery")
    entry = (root / row["entry"]).resolve()
    if not entry.is_relative_to(root) or "--network=none" not in model_worker.command(
        "review"
    ):
        raise ValueError("Invalid delivery or worker configuration")
    proc, raw = model_worker.execute(root, entry, {"plate": spec})
    if proc.returncode or not raw:
        raise ValueError("Could not rebuild plate in isolation")
    report = json.loads(
        proc.stdout.strip().splitlines()[-1].removeprefix("SCA_ACCEPTANCE ")
    )
    if not report.get("checks") or not all(c["ok"] for c in report["checks"]):
        raise ValueError("Rebuilt geometry failed checks")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rebuilt.step"
        path.write_bytes(raw)
        print(row["trial"], "rebuilt difference mm³", compare_all(reference, path, 1))


def compare_drawing(step, spec):
    """Build a reference from fresh PNG measurements. The user did not fix the Z datum."""
    import math

    import simplecadapi as scad
    from simplecadapi.versioning.geometry import _native, _solids, _volume
    from tools.check_submission import compare

    (actual,) = _solids(_native.import_step(step, require_valid=True)._native_wrapped)
    z = actual._bounds()[2]
    blank = scad.make_box_rsolid(
        spec["length"], spec["width"], spec["thickness"], bottom_face_center=(0, 0, z)
    )
    holes = [
        scad.make_cylinder_rsolid(
            spec["hole"] / 2, spec["thickness"] + 2, bottom_face_center=(x, y, z - 1)
        )
        for x, y in spec["centers"]
    ]
    expected = scad.cut_rsolid(blank, holes)
    delta = compare(actual, expected) + compare(expected, actual)
    if not math.isfinite(delta) or delta > 0.001:
        raise ValueError(f"Plate differs from drawing by {delta} mm³")
    return {"base_z": z, "volume": round(_volume(actual), 6), "difference_mm3": delta}


def check_plates(rows, folder=PLATES, *, rebuild=False):
    """Re-read the PNG itself and the final STEP without consulting the model."""
    import base64

    from simplecadapi.editor.image_plate import read_plate
    from tools.bench_image_plate import reopened

    if [row["trial"] for row in rows] != list(DRAWINGS[0]):
        raise ValueError("Expected A and B")
    for key in ("model", "image", "cache", "runtime", "execution", "limit", "arm"):
        if rows[0][key] != rows[1][key]:
            raise ValueError("Changed " + key)
    for row in rows:
        validate_receipt(row)
        name = row["trial"]
        raw = (EVIDENCE / "image-pair" / (name[-1] + ".png")).read_bytes()
        expected = read_plate(PLATE_PROMPT, base64.b64encode(raw).decode("ascii"))
        if row["prompt"] != PLATE_PROMPT or row["detection"] != dict(
            expected, ready=True
        ):
            raise ValueError("Image measurements or prompt changed")
        step = folder / (name + ".step")
        if not row["delivered"]:
            if step.exists() or row["verified"] or row["first_valid_s"] is not None:
                raise ValueError("Unexpected delivery")
            continue
        if digest(step) != row["step_sha256"]:
            raise ValueError("Plate STEP changed")
        if row["entry"] not in row["files"]:
            raise ValueError("Missing model entry")
        for rel, sha in row["files"].items():
            source = (folder / name / rel).resolve()
            if (
                not source.is_relative_to((folder / name).resolve())
                or digest(source) != sha
            ):
                raise ValueError("Plate source changed")
        if not row["verified"]:
            continue
        dims, holes = reopened(step)
        spec = expected["plate"]
        if len(holes) != spec["count"] or any(
            sum(
                (x - a) ** 2 + (y - b) ** 2 <= 0.01 and abs(d - spec["hole"]) <= 0.1
                for x, y, d in holes
            )
            != 1
            for a, b in spec["centers"]
        ):
            raise ValueError("Reopened plate disagrees with the image")
        if not row["checks"] or not all(c["ok"] for c in row["checks"]):
            raise ValueError("Incomplete plate checks")
        if len(holes) != len(row["holes"]) or any(
            abs(a - b) > 1e-6
            for as_built, stored in zip(
                [dims, *holes], [row["dimensions"], *row["holes"]], strict=True
            )
            for a, b in zip(as_built, stored, strict=True)
        ):
            raise ValueError("Logged dimensions differ from STEP")
        print(name, dims, holes, compare_drawing(step, spec), flush=True)
        if rebuild:
            _rebuild(folder, row, spec, step)


def check_examples(rows, *, rebuild=False):
    """Validate the scripted example independently of the paid delivery count."""
    import tempfile

    from simplecadapi.editor.image_plate import example
    from tools.bench_image_plate import reopened

    folder = EVIDENCE / "image-pair/guided"
    archive = read(folder / "results.json")
    if archive["provider"] != "scripted-guidance":
        raise ValueError("Unexpected example provenance")
    for paid, sample in zip(rows, archive["cases"], strict=True):
        name = sample["image"]
        if (
            name not in ("A", "B")
            or paid["trial"] != "plate-" + name
            or paid["detection"] != sample["detection"]
            or sample["prompt"] != PLATE_PROMPT
        ):
            raise ValueError("Unmatched drawing")
        spec = sample["detection"]["plate"]
        source = folder / (name + ".py")
        step = folder / (name + ".step")
        if (
            source.read_text("utf8") != example(spec)
            or digest(step) != sample["step_sha256"]
            or not sample["checks"]
            or not all(c["ok"] for c in sample["checks"])
        ):
            raise ValueError("Changed example or checks")
        dims, holes = reopened(step)
        if (
            dims != sample["dimensions"]
            or holes != sample["holes"]
            or sorted([x, y, spec["hole"]] for x, y in spec["centers"]) != holes
        ):
            raise ValueError("Example STEP does not match the drawing")
        print("scripted example", name, dims, holes, flush=True)
        if rebuild:
            with tempfile.TemporaryDirectory() as temp:
                trial = Path(temp) / name
                trial.mkdir()
                shutil.copyfile(source, trial / "plate.py")
                model = {"trial": name, "entry": "plate.py", "files": ["plate.py"]}
                _rebuild(Path(temp), model, spec, step)


def plate_comparison(before, after):
    """Compare delivered status and costs without treating a timeout as a valid time."""
    for old, new in zip(before, after, strict=True):
        for key in (
            "trial",
            "model",
            "prompt",
            "detection",
            "limit",
            "cache",
            "execution",
            "image",
            "arm",
        ):
            if old[key] != new[key]:
                raise ValueError("Changed plate condition: " + key)

    def totals(rows):
        for row in rows:
            validate_receipt(row)
        return {
            key: round(sum(r[key] for r in rows), 3)
            for key in (
                "verified",
                "attempts",
                "retries",
                "missing_usage",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "lookups",
                "elapsed_s",
            )
        }

    return {"before": totals(before), "after": totals(after)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", choices=["ucp", "plate"], required=True)
    parser.add_argument("--export-from", type=Path)
    parser.add_argument("--dest", type=Path)
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Also rebuild delivered plates in the offline Docker worker",
    )
    args = parser.parse_args()
    ucp = args.batch == "ucp"
    if ucp and args.rebuild:
        parser.error("--rebuild requires --batch plate")
    folder = args.dest or (UCP if ucp else PLATES)
    if args.export_from:
        if not args.dest:
            parser.error(
                "Choose a new --dest and review the exported evidence before publishing"
            )
        rows = export(args.export_from.resolve(), folder, PAIRS if ucp else DRAWINGS)
    else:
        rows = read(folder / "trials.json")
    if ucp:
        for row in rows:
            validate_receipt(row)
        print(json.dumps(summarize(rows, cases=("ucp",)), indent=2))
        verify_geometry(rows, folder)
    else:
        check_plates(rows, folder, rebuild=args.rebuild)
        if not args.export_from and folder == PLATES:
            check_examples(rows, rebuild=args.rebuild)
            latest = read(PLATE_RETEST / "trials.json")
            check_plates(latest, PLATE_RETEST, rebuild=args.rebuild)
            print(json.dumps(plate_comparison(rows, latest), indent=2))
            rows = latest
    print("paid verified", sum(row["verified"] for row in rows), "/", len(rows))


if __name__ == "__main__":
    main()
