"""Export only measured receipts, never provider text, private chat logs or drafts."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from tools.bench_cad_pairs import DRAWINGS, PAIRS, PLATE_PROMPT
from tools.compare_infra import summarize, validate_trial, verify_geometry

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence"
UCP = EVIDENCE / "infra/retest"
UCP_PREFLIGHT = EVIDENCE / "infra/preflight"
UCP_RECOVERY = EVIDENCE / "infra/recovery"
UCP_DELIVERY = EVIDENCE / "infra/auto-delivery"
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


def run_category(result):
    """Record a bounded category, never unfiltered model output or local paths."""
    if result.get("ok"):
        return "passed"
    if result.get("error") == "Geometry mismatch":
        return "geometry"
    code = result.get("code")
    if code in {
        "connector_ref",
        "sketch_point_ref",
        "revision_invalid",
        "not_notebook",
        "duplicate_definition",
        "discarded_return",
        "PROBE_BUDGET_EXHAUSTED",
    }:
        return code
    detail = str(result.get("error", ""))
    for fragment, label in (
        ("No module named 'OCP'", "missing_ocp"),
        ("no 6-value bounding box accessor", "bounds_accessor"),
        ("must be a ConnectorRef", "connector_type"),
        ("_rsketch(): incompatible function arguments", "sketch_arguments"),
        ("Operation: sketch_solve", "sketch_solve"),
        ("ProductSceneError: entity feature output does not resolve", "feature_output"),
        ("The cut tool solid does not intersect", "nonintersecting_cut"),
        ("unreachable from any grounded component", "ungrounded"),
        ("Operation: solve_assembly_constraints", "assembly_solve"),
        ("Expected up to 8 joint poses", "pose_arguments"),
        ("Notebook verifier: FAIL", "notebook_check"),
        ("NameError", "name_error"),
        ("override them together", "override_group"),
        ("no connector_id", "connector_id"),
        ("AssertionError", "assertion"),
        ("ProductNotFoundError", "product_selection"),
        ("TypeError", "type_error"),
    ):
        if fragment in detail:
            return label
    return "other"


def match_attempts(events, requests, model):
    """Check the configured model even when a timeout yields no response metadata."""
    if (
        not events
        or events[0].get("event") != "start"
        or events[0].get("model") != model
    ):
        raise ValueError("Unexpected requested model")
    provider = [e for e in events if e["event"] == "provider"]
    for req, event in zip(requests, provider, strict=True):
        failed = bool(event.get("error"))
        if (
            event.get("usage") != req.get("usage")
            or failed != bool(req.get("error"))
            or failed == bool(req.get("response"))
        ):
            raise ValueError("Provider trace and reserved HTTP attempts disagree")
        if event.get("model") != model and not (failed and "model" not in event):
            raise ValueError("Provider model changed")
        req["attempt"] = event["attempt"]
        if failed:
            req["failure"] = {
                "CONNECTION_TIMEOUT": "timeout",
                "INCOMPLETE_RESPONSE": "incomplete_response",
            }.get(event["error"], "provider_error")
        if (
            failed
            and req["failure"] == "timeout"
            and event.get("phase") in ("open", "first_event", "stream", "trailer")
        ):
            req["timeout_phase"] = event["phase"]
        if failed and event.get("phase") in (
            "open",
            "first_event",
            "stream",
            "trailer",
        ):
            # Never publish a raw upstream status, exception or tool payload.
            req["phase"] = event["phase"]
            if event.get("cause") in (
                "http_interruption",
                "length",
                "provider_incomplete",
                "done",
                "eof",
                "transport",
                "timeout",
                "invalid_data",
                "limit",
            ):
                req["cause"] = event["cause"]
            if event.get("finish_reason") in (
                "length",
                "stop",
                "tool_calls",
                "content_filter",
                "other",
            ):
                req["finish_reason"] = event["finish_reason"]
            for key in ("calls_seen", "complete_calls", "events_received"):
                if type(event.get(key)) is int and event[key] >= 0:
                    req[key] = event[key]
        if not failed and event.get("stream_interruption") == "trailer":
            req["trailer_interruption"] = True
        if not failed and event.get("stream_timeout") == "trailer":
            req["trailer_timeout"] = True
    return provider


def failed_measurements(result):
    """Export only host measurements. Omit notebook names, messages and file paths."""
    allowed = {"instances", "interference", "seat.spacing_x", "sleeve.spacing_x"}
    allowed.update(
        f"{part}.{field}"
        for part in ("shaft", "seat", "sleeve")
        for field in (
            "step_bounds",
            "inner_axis_error",
            "outer_axis_error",
            "volume_mm3",
            "slot_center_x",
            "slot_center_y",
            "slot_length",
            "slot_width",
            "slot_open",
            "bore",
            "diameter",
            "center_x",
            "size_x",
        )
    )
    return [
        {
            key: c[key]
            for key in ("feature", "actual", "expected", "tolerance")
            if key == "feature" or type(c.get(key)) in (int, float)
        }
        for c in result.get("failures", [])
        if c.get("feature") in allowed
    ]


def count_action(req, event):
    """Associate tool activity with a paid request without disclosing paths or content."""
    tool = event["name"]
    if tool in ("read_skill", "api_reference"):
        kind = "lookups"
    elif tool in ("write_file", "edit_file"):
        path = event.get("arguments", {}).get("path", "")
        result = event.get("result")
        written = result.get("written") if isinstance(result, dict) else None
        if not isinstance(path, str) or not isinstance(written, str):
            return
        path = path.replace("\\", "/")
        if written.replace("\\", "/") != path:
            return
        if path.endswith(".md"):
            kind = "notes"
        elif path.startswith("scratch/") or path == "probe.py":
            kind = "probes"
        elif path.endswith(".py"):
            kind = "sources"
        else:
            return
    else:
        return
    req[kind] = req.get(kind, 0) + 1


def snapshot(raw, name, target, settings):
    from tools.bench_suite import verify_snapshot

    trial = raw / name
    meta = read(trial / "meta.json")
    result = trial / "initial"
    r = read(result / "result.json")
    events = read(result / "trace.json")["events"]
    plate = name.startswith("plate-")
    arm = 0 if plate else int(name[-1])
    delivery = settings.get("comparison") == "auto_delivery"
    if (
        meta["trial"] != name
        or meta["hints"] != ("1" if delivery else str(arm))
        or (delivery and (plate or meta.get("auto_delivery") != str(arm)))
        or any(meta[k] != v for k, v in settings.items())
    ):
        raise ValueError("Trial configuration changed")
    requests = [read(p) for p in sorted((result / "requests").glob("attempt-*.json"))]
    provider = match_attempts(events, requests, settings["model"])
    runs = []
    entries = {}
    request = 0
    for event in events:
        if event["event"] == "provider":
            request += 1
        if request and not plate and event["event"] == "tool":
            count_action(requests[request - 1], event)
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
        if not plate:
            runs[-1].update(request=request, category=run_category(resp))
            if delivery:
                # Compare retests within a trial without publishing notebook paths.
                path = event["arguments"].get("path")
                if isinstance(path, str) and path:
                    runs[-1]["entry_index"] = entries.setdefault(
                        path.replace("\\", "/"), len(entries) + 1
                    )
            if delivery and runs[-1]["ok"] and not runs[-1]["component"]:
                report = resp["report"]
                checks = report.get("checks", [])
                runs[-1]["host_pass"] = (
                    report.get("coverage", {}).get("status") == "full"
                    and bool(checks)
                    and all(c.get("ok") is True for c in checks)
                )
            # Retain the working source digest for comparing whole and part checks.
            rev = resp.get("working_revision") or resp.get("revision")
            if isinstance(rev, str) and re.fullmatch("[0-9a-f]{64}", rev):
                runs[-1]["source_sha256"] = rev
            if runs[-1]["category"] == "geometry":
                runs[-1]["measurements"] = failed_measurements(resp)
            elif runs[-1]["category"] == "sketch_solve":
                if delivery:
                    sketch = resp.get("sketch") or {}
                    runs[-1]["feedback"] = bool(sketch and resp.get("diagnostic"))
                    runs[-1]["stalled"] = sketch.get("stalled") is True
                detail = resp.get("error", "")
                if "status 'conflicting'" in detail:
                    runs[-1]["conflicting"] = True
                for label, key in (
                    ("remaining DOF", "remaining_dof"),
                    ("constraint count", "constraints"),
                ):
                    if match := re.search(rf"- {label}: (\d{{1,6}})\b", detail):
                        runs[-1][key] = int(match[1])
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
        checkpoint = ev.get("checkpoint")
        if checkpoint and not r["delivered"]:
            workspace = trial / "workspace"
            if not verify_snapshot(workspace, checkpoint):
                raise ValueError("Checkpoint changed")
            candidate = workspace / checkpoint["directory"] / checkpoint["step"]
            shutil.copyfile(candidate, target / (name + ".checkpoint.step"))
            row["checkpoint_sha256"] = checkpoint["step_sha256"]
        checks = ev.get("checks", [])
        row.update(
            case="ucp",
            pair=int(name.split("-")[1]),
            host={
                "checks": len(checks),
                "passed": sum(c.get("ok") is True for c in checks),
                "interference": sum(c.get("feature") == "interference" for c in checks),
                "full_coverage": ev.get("coverage", {}).get("status") == "full",
                "finished_at_limit": ev.get("finished_at_limit") is True,
            },
        )
    if delivery:
        actual = ev.get("auto_delivered") is True
        recorded = [
            e["report"].get("step_sha256")
            for e in events
            if e["event"] == "model_acceptance"
            and e["report"].get("auto_delivered") is True
        ]
        if recorded != ([sha] if actual else []):
            raise ValueError("Delivery result and trace disagree")
        row["auto_delivery"] = meta["auto_delivery"]
        row["host"]["auto_delivered"] = actual
        motion = ev.get("placement", {}).get("has_motion")
        if type(motion) is bool:
            row["host"]["has_motion"] = motion
        if "coverage" in ev:
            row["host"]["unverified_count"] = len(ev["coverage"].get("unverified", []))
        row["host"]["rechecked_components"] = len(ev.get("rechecked_components", []))
        row["host"]["saved_draft_files"] = sum(
            e["files"]
            for e in events
            if e["event"] == "draft"
            and e.get("action") == "saved"
            and type(e.get("files")) is int
        )
    validate_receipt(row)
    return row


def validate_receipt(row):
    """Recompute retries, elapsed categories and the first full build from events."""
    validate_trial(row)
    if row.get("comparison") == "auto_delivery":
        host = row["host"]
        if (
            row.get("auto_delivery") != str(row["arm"])
            or row.get("hints_fixed") != "1"
            or row.get("timeout_s") != 240
            or type(host.get("auto_delivered")) is not bool
        ):
            raise ValueError("Invalid delivery comparison controls")
        if host["auto_delivered"] and (
            not row["arm"]
            or not row["delivered"]
            or host["finished_at_limit"]
            or not host["full_coverage"]
            or not host["checks"]
            or host["passed"] != host["checks"]
            or not host["interference"]
        ):
            raise ValueError("Inconsistent automatic delivery")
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


def profile(row):
    """Attribute observed cost only. A rejected or replaced STEP has no qualifying cost."""
    validate_receipt(row)
    runs = row["runs"]
    previous = 1
    first = None
    for run in runs:
        current = run["request"]
        if not previous <= current <= row["attempts"] or run["ok"] != (
            run["category"] == "passed"
        ):
            raise ValueError("Invalid CAD request or status")
        previous = current
        if (
            first is None
            and row["verified"]
            and run["ok"]
            and not run["component"]
            and run["sha256"] == row["step_sha256"]
            and run["seconds"] == row["first_valid_s"]
        ):
            first = current
    costs = row["requests"][:first] if first else []
    tokens = (
        sum(req["usage"]["total_tokens"] for req in costs)
        if costs and all(req.get("usage") for req in costs)
        else None
    )
    actions = {}
    if "finished_at_limit" in row.get("host", {}):
        requests = row["requests"]
        if sum(req.get("lookups", 0) for req in requests) != row["lookups"]:
            raise ValueError("Inconsistent lookup count")
        if row["host"]["finished_at_limit"] and (
            row["attempts"] != row["limit"] or not row["delivered"]
        ):
            raise ValueError("Inconsistent limit delivery")
        actions = {
            "first_source_request": next(
                (i for i, req in enumerate(requests, 1) if req.get("sources")), None
            ),
            "first_whole_request": next(
                (run["request"] for run in runs if not run["component"]), None
            ),
            "tokens_after_valid": row["total_tokens"] - tokens
            if tokens is not None and not row["missing_usage"]
            else None,
            "timeouts": sum(req.get("failure") == "timeout" for req in requests),
            "trailer_timeouts": sum(
                bool(req.get("trailer_timeout")) for req in requests
            ),
            "finished_at_limit": row["host"]["finished_at_limit"],
        }
    return {
        **actions,
        "trial": row["trial"],
        "first_valid_request": first,
        "tokens_to_first_valid": tokens,
        "later_requests": row["attempts"] - first if first else None,
        "model_s": row["model_s"],
        "cad_s": row["cad_s"],
        "failed_cad_s": round(sum(r["duration_s"] for r in runs if not r["ok"]), 3),
        "component_s": round(sum(r["duration_s"] for r in runs if r["component"]), 3),
        "whole_s": round(sum(r["duration_s"] for r in runs if not r["component"]), 3),
        "lookups": row["lookups"],
    }


def host_closeout(row):
    """Measure post-check activity even if a later edit replaced the first STEP."""
    first = next((r for r in row["runs"] if r.get("host_pass")), None)
    if first is None:
        return None
    if not first["ok"] or first["component"] or not first["sha256"]:
        raise ValueError("Missing successful whole build")
    later = row["requests"][first["request"] :]
    return {
        "request": first["request"],
        "seconds": first["seconds"],
        "matches_delivery": row["delivered"] and first["sha256"] == row["step_sha256"],
        "later_requests": len(later),
        "later_tokens": sum(r["usage"]["total_tokens"] for r in later)
        if all(r.get("usage") for r in later)
        else None,
        "later_source_writes": sum(r.get("sources", 0) for r in later),
    }


def delivery_costs(rows):
    """Separate work through the first qualifying build from subsequent requests."""
    if not rows or any(r.get("comparison") != "auto_delivery" for r in rows):
        raise ValueError("Expected automatic delivery trials")
    paired = summarize(rows, cases=("ucp",))["pairs"]
    matched = {p["pair"] for p in paired if all(p["passed"])}
    complete = {p["pair"] for p in paired if p["change_tokens"] is not None}
    costs = {}
    for arm in (0, 1):
        trials = [r for r in rows if r["arm"] == arm]
        values = {r["pair"]: profile(r) for r in trials}
        costs[arm] = {
            "auto_delivered": sum(r["host"]["auto_delivered"] for r in trials),
            "after_host_pass": {r["trial"]: host_closeout(r) for r in trials},
            "matched_pairs": len(matched),
            "token_pairs": len(complete),
            "requests_after_valid": sum(values[i]["later_requests"] for i in matched)
            if matched
            else None,
            "elapsed_after_valid_s": round(
                sum(
                    r["elapsed_s"] - r["first_valid_s"]
                    for r in trials
                    if r["pair"] in matched
                ),
                3,
            )
            if matched
            else None,
            **{
                key: sum(values[i][key] for i in complete) if complete else None
                for key in ("tokens_to_first_valid", "tokens_after_valid")
            },
        }
    return costs


def review_checkpoints(rows, folder):
    """Check unpromoted geometry without changing the official success count."""
    from industrial_oracle import check_step

    if not __debug__:
        raise ValueError("The geometry oracle needs assertions")
    for row in rows:
        path = folder / (row["trial"] + ".checkpoint.step")
        sha = row.get("checkpoint_sha256")
        if not sha:
            if path.exists():
                raise ValueError("Unexpected checkpoint")
            continue
        if (
            row["delivered"]
            or row["verified"]
            or digest(path) != sha
            or not any(
                run["ok"] and not run["component"] and run["sha256"] == sha
                for run in row["runs"]
            )
        ):
            raise ValueError("Unmatched checkpoint")
        try:
            check_step(path, row["case"], 1)
        except AssertionError as exc:
            print(row["trial"], "checkpoint only, geometry rejected", exc)
        else:
            print(row["trial"], "checkpoint geometry passed, excluded from deliveries")


def export(raw, target, waves):
    controls = read(raw / "controls.json")
    if controls["waves"] not in (
        [list(w) for w in waves],
        [list(w) for w in PAIRS + DRAWINGS],
    ):
        raise ValueError("Unexpected trial allocation")
    settings = controls["settings"]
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
    archive = parser.add_mutually_exclusive_group()
    archive.add_argument(
        "--auto-delivery",
        action="store_true",
        help="Review the paired automatic delivery experiment with hints held fixed",
    )
    archive.add_argument(
        "--recovery",
        action="store_true",
        help="Review the UCP batch after stream and final-turn recovery changes",
    )
    archive.add_argument(
        "--preflight",
        action="store_true",
        help="Review the archived UCP batch with literal-argument checks",
    )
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
    if (args.preflight or args.recovery or args.auto_delivery) and (
        not ucp or args.dest or args.export_from
    ):
        parser.error("Archive flags only select packaged UCP experiments")
    folder = args.dest or (UCP if ucp else PLATES)
    if args.preflight:
        folder = UCP_PREFLIGHT
    elif args.recovery:
        folder = UCP_RECOVERY
    elif args.auto_delivery:
        folder = UCP_DELIVERY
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
        if any("request" in run for row in rows for run in row["runs"]):
            if any("request" not in run for row in rows for run in row["runs"]):
                raise ValueError("Incomplete per-run diagnostics")
            print(json.dumps([profile(row) for row in rows], indent=2))
        if args.auto_delivery or any(
            r.get("comparison") == "auto_delivery" for r in rows
        ):
            print(json.dumps(delivery_costs(rows), indent=2))
        verify_geometry(rows, folder)
        review_checkpoints(rows, folder)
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
