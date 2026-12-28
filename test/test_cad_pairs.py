"""No provider calls. Exercise the real attachment path and its HTTP guard."""

import base64
import json
import sys
from unittest.mock import Mock
from urllib.request import Request

import pytest

from tools import bench_cad_pairs as bench
from tools.review_cad_pairs import EVIDENCE


def test_dry_run_does_not_allocate(monkeypatch, tmp_path, capsys):
    output = tmp_path / "paid"
    monkeypatch.setattr(
        sys, "argv", ["bench", "--batch", "all", "--output", str(output)]
    )
    monkeypatch.setattr(bench, "controls", lambda: pytest.fail("paid path entered"))
    bench.main()
    assert "256" in capsys.readouterr().out
    assert not output.exists()


def test_empty_project_and_raw_image_boundary(tmp_path, monkeypatch):
    from test_model_acceptance import reply

    from simplecadapi.editor import direct_chat
    from tools import bench_linkage_chat

    def connect(root, base, model):
        assert not root.exists()
        client = direct_chat.DirectChat(root, base, model, "fixture")
        client._http.open = Mock(
            side_effect=AssertionError("unexpected network access")
        )
        return client

    raw = (EVIDENCE / "image-pair/A.png").read_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    seen = []

    def fake_turn(client, thread, turn, prompt, dest):
        assert prompt == bench.PLATE_PROMPT
        for value in (encoded, "data:image/png;base64,example", {"image_url": "test"}):
            data = json.dumps({"model": bench.MODEL, "messages": [value]}).encode()
            with pytest.raises(RuntimeError, match="stay local"):
                client._http.open(Request(bench.BASE + "/chat/completions", data=data))
        client._agent_request = Mock(return_value=reply(text="test"))
        list(
            client.stream(
                {
                    "thread": thread,
                    "client_message_id": "1",
                    "text": prompt,
                    "agent_mode": True,
                }
            )
        )
        payload = client._agent_request.call_args.args[0]
        assert encoded not in json.dumps(payload)
        msg = payload["messages"][-1]["content"]
        assert json.loads(msg.split("PLATE_MM=")[1])["centers"] == [[-35, 0], [35, 0]]
        assert encoded.encode() not in client.db.read_bytes()
        for f in (client.root / ".sca-editor/tasks").glob("*.jsonl"):
            assert encoded.encode() not in f.read_bytes()
        dest.mkdir()
        seen.append(thread)
        return {"delivered": False, "attempts": 1, "elapsed_s": 1}

    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    monkeypatch.setattr(bench, "controls", lambda: {"limit": 32})
    monkeypatch.setattr(direct_chat, "connect_direct", connect)
    monkeypatch.setattr(bench_linkage_chat, "run_turn", fake_turn)
    bench.run_one(tmp_path, "plate-A", bench.controls())
    with pytest.raises(FileExistsError):
        bench.run_one(tmp_path, "plate-A", bench.controls())
    assert len(seen) == 1


def test_fails_before_creating_client_if_image_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "controls", lambda: {"image": "changed"})
    with pytest.raises(ValueError, match="Changed runtime"):
        bench.run_one(tmp_path, "ucp-1-0", {"image": "original"})
    assert not (tmp_path / "ucp-1-0").exists()


def test_reading_requires_the_matching_drawing_and_unchanged_source(tmp_path):
    import shutil

    from tools.review_cad_pairs import check_plates, digest, read

    archive = EVIDENCE / "image-pair"
    rows = []
    for item in read(archive / "results.json")["cases"]:
        name = "plate-" + item["image"]
        step = tmp_path / (name + ".step")
        shutil.copyfile(archive / (item["image"] + ".step"), step)
        model = tmp_path / name / "plate.py"
        model.parent.mkdir()
        shutil.copyfile(archive / (item["image"] + ".py"), model)
        rows.append(
            {
                **item,
                "trial": name,
                "model": "fixture",
                "cache": "cold",
                "execution": "docker",
                "limit": 32,
                "runtime": "testing",
                "arm": 0,
                "image": "docker-fixture",
                "attempts": 1,
                "delivered": True,
                "verified": True,
                "requests": [{"reserved": True, "attempt": 1, "seconds": 0.1}],
                "model_s": 0.1,
                "cad_s": 0.5,
                "failed_runs": 0,
                "first_whole_s": 1,
                "missing_usage": 1,
                "retries": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "runs": [
                    {
                        "ok": True,
                        "sha256": digest(step),
                        "seconds": 1,
                        "duration_s": 0.5,
                        "component": False,
                    }
                ],
                "first_valid_s": 1,
                "elapsed_s": 2,
                "entry": "plate.py",
                "files": {"plate.py": digest(model)},
            }
        )
    check_plates(rows, tmp_path)
    with pytest.raises(ValueError, match="measurements"):
        check_plates([dict(rows[0], detection=rows[1]["detection"]), rows[1]], tmp_path)
    model.write_text("changed")
    with pytest.raises(ValueError, match="source changed"):
        check_plates(rows, tmp_path)

    with pytest.raises(ValueError, match="timings"):
        check_plates([dict(rows[0], cad_s=0.3), rows[1]], tmp_path)


def test_shipped_trials_match_receipts_and_keep_the_two_paid_failures():
    from tools.compare_infra import summarize
    from tools.review_cad_pairs import (
        PLATES,
        UCP,
        check_examples,
        check_plates,
        read,
        validate_receipt,
    )

    shaft = read(UCP / "trials.json")
    for row in shaft:
        validate_receipt(row)
    summary = summarize(shaft, cases=("ucp",))
    assert summary["matched_pairs"] == 3
    assert summary["wins"]["elapsed_s"] == 1
    assert summary[0]["attempts"] + summary[1]["attempts"] == 141
    plates = read(PLATES / "trials.json")
    check_plates(plates)
    check_examples(plates)
    for row in plates:
        assert row["attempts"] == 32 and row["failure"] == "limit"
        assert not row["delivered"] and not row["verified"]
        assert row["first_whole_s"] is None
        assert all(run["component"] for run in row["runs"])
        scratch = [a for a in row["actions"] if a["scope"] == "scratch"]
        assert scratch and min(a["request"] for a in scratch) > 20


def test_concurrent_batch_prompts_once_without_persisting_key(tmp_path, monkeypatch):
    import io

    output = tmp_path / "new"
    monkeypatch.setattr(
        sys, "argv", ["bench", "--paid", "--batch", "plate", "--output", str(output)]
    )
    monkeypatch.setattr(bench, "controls", lambda: {"limit": 32})
    prompt = Mock(return_value="unit-test-fixture")
    monkeypatch.setattr(bench, "batch_key", prompt)
    jobs = []

    def spawn(cmd, stdin):
        assert "unit-test-fixture" not in str(cmd)
        assert stdin == bench.subprocess.PIPE
        job = Mock(stdin=io.BytesIO())
        job.wait.return_value = 1
        jobs.append(job)
        return job

    monkeypatch.setattr(bench.subprocess, "Popen", spawn)
    with pytest.raises(RuntimeError, match="Incomplete wave"):
        bench.main()
    assert len(jobs) == 2 and all(job.stdin.closed for job in jobs)
    prompt.assert_called_once()
    assert b"unit-test-fixture" not in (output / "controls.json").read_bytes()


def test_paid_plates_and_repair_are_distinct_from_scripted_samples():
    from simplecadapi.editor.image_plate import example
    from tools.review_cad_pairs import (
        PLATE_RETEST,
        PLATES,
        check_plates,
        plate_comparison,
        read,
    )

    before = read(PLATES / "trials.json")
    after = read(PLATE_RETEST / "trials.json")
    check_plates(after, PLATE_RETEST)
    change = plate_comparison(before, after)
    assert [change[k]["verified"] for k in ("before", "after")] == [0, 2]
    assert change["after"]["attempts"] == 29
    assert change["after"]["total_tokens"] == 897478
    assert all(r["plate_guidance_events"] == 1 for r in after)
    a, b = after
    for row in after:
        path = PLATE_RETEST / row["trial"] / row["entry"]
        assert path.read_text("utf8") != example(row["detection"]["plate"])
    assert a["first_whole_s"] == a["first_valid_s"]
    assert b["first_whole_s"] < b["first_valid_s"]
    assert any(
        r["tool"] == "edit_file" and r["scope"] == "source" for r in b["actions"]
    )
    with pytest.raises(ValueError, match="condition"):
        plate_comparison(before, [dict(a, detection=b["detection"]), b])


def test_plate_drawing_reference_detects_wrong_position_even_at_same_volume():
    from tools.review_cad_pairs import PLATE_RETEST, compare_drawing, read

    row = read(PLATE_RETEST / "trials.json")[0]
    spec = row["detection"]["plate"]
    spec["centers"][0][0] += 2
    with pytest.raises(ValueError, match="differs from drawing"):
        compare_drawing(PLATE_RETEST / "plate-A.step", spec)


def test_profile_counts_until_the_verified_step_and_excludes_missing_usage():
    from tools.review_cad_pairs import PLATE_RETEST, profile, read

    row = read(PLATE_RETEST / "trials.json")[1]
    for request, run in zip((12, 14, 16), row["runs"], strict=True):
        run.update(request=request, category="passed" if run["ok"] else "other")
    data = profile(row)
    assert data["first_valid_request"] == 16
    assert data["later_requests"] == 3
    assert data["tokens_to_first_valid"] == sum(
        req["usage"]["total_tokens"] for req in row["requests"][:16]
    )
    assert data["failed_cad_s"] == 17.843
    assert data["whole_s"] == 25.499
    assert data["component_s"] == 9.078
    for i in [18, 0]:
        req = row["requests"][i]
        for k, v in req.pop("usage").items():
            row[k] -= v
        row["missing_usage"] += 1
        assert profile(row)["tokens_to_first_valid"] == (
            data["tokens_to_first_valid"] if i == 18 else None
        )
    row["runs"][2]["request"] = 10
    with pytest.raises(ValueError, match="Invalid CAD"):
        profile(row)


def test_failed_profile_cannot_count_a_successful_component_as_delivery():
    from tools.review_cad_pairs import PLATES, profile, read

    row = read(PLATES / "trials.json")[1]
    for i, run in enumerate(row["runs"], 1):
        run.update(request=i, category="passed")
    data = profile(row)
    assert data["first_valid_request"] is None and data["tokens_to_first_valid"] is None
    assert data["whole_s"] == 0 and data["later_requests"] is None


def test_response_timeout_has_no_model_but_still_counts_as_attempt():
    from tools.review_cad_pairs import match_attempts

    start = {"event": "start", "model": bench.MODEL}
    error = {
        "event": "provider",
        "error": "CONNECTION_TIMEOUT",
        "usage": None,
        "attempt": 1,
    }
    req = {"reserved": True, "error": "ResponseError", "usage": None}
    match_attempts([start, error], [req], bench.MODEL)
    assert req["attempt"] == 1 and req["failure"] == "timeout" and req["usage"] is None
    with pytest.raises(ValueError, match="requested model"):
        match_attempts([dict(start, model="other"), error], [req], bench.MODEL)
    with pytest.raises(ValueError, match="model changed"):
        match_attempts([start, dict(error, model="other")], [req], bench.MODEL)
    with pytest.raises(ValueError, match="model changed"):
        match_attempts(
            [start, {"event": "provider", "attempt": 1}],
            [{"response": True}],
            bench.MODEL,
        )
    with pytest.raises(ValueError, match="disagree"):
        match_attempts([start, error], [dict(req, response=True)], bench.MODEL)


def test_preflight_archive_keeps_timeout_and_unpromoted_checkpoint():
    from tools.compare_infra import summarize
    from tools.review_cad_pairs import UCP_PREFLIGHT, digest, profile, read

    rows = read(UCP_PREFLIGHT / "trials.json")
    report = summarize(rows, cases=("ucp",))
    assert report["matched_pairs"] == report["token_pairs"] == 1
    assert report[0]["verified"] == 1 and report[1]["verified"] == 3
    assert report[0]["complete_total_tokens"] is None
    assert report[1]["complete_total_tokens"] == 2274305
    for r in rows:
        assert r["guidance_events"] == r["arm"]
        data = profile(r)
        if r["trial"] == "ucp-2-0":
            assert r["requests"][-1]["failure"] == "timeout"
            assert r["missing_usage"] == 1 and not r["delivered"]
        if r["trial"] == "ucp-3-0":
            assert r["checkpoint_sha256"] == digest(
                UCP_PREFLIGHT / "ucp-3-0.checkpoint.step"
            )
            assert not (UCP_PREFLIGHT / "ucp-3-0.step").exists()
            assert not r["delivered"] and data["first_valid_request"] is None
            assert r["runs"][-1]["request"] == 31 and r["attempts"] == 32


@pytest.mark.parametrize(
    "phase", ["open", "first_event", "stream", "trailer", "private text"]
)
def test_export_only_known_timeout_phases(phase):
    from tools.review_cad_pairs import match_attempts

    events = [
        {"event": "start", "model": bench.MODEL},
        {
            "event": "provider",
            "attempt": 1,
            "model": bench.MODEL,
            "stream_timeout": "trailer",
        },
        {
            "event": "provider",
            "attempt": 1,
            "error": "CONNECTION_TIMEOUT",
            "phase": phase,
        },
    ]
    requests = [{"response": True}, {"error": "ResponseError"}]
    match_attempts(events, requests, bench.MODEL)
    assert requests[0] == {"response": True, "attempt": 1, "trailer_timeout": True}
    assert requests[1]["failure"] == "timeout"
    assert requests[1].get("timeout_phase") == (
        None if phase == "private text" else phase
    )


def test_recovery_action_counts_only_confirmed_writes_and_lookups():
    from tools.review_cad_pairs import count_action

    req = {}
    for path in ("scratch/check.py", "probe.py", "notes.md", "parts/seat.py"):
        event = {
            "name": "write_file",
            "arguments": {"path": path, "content": "private"},
        }
        count_action(req, dict(event, result={"error": "failed"}))
        count_action(req, dict(event, result={"written": path.replace("/", "\\")}))
    for name in ("read_skill", "api_reference", "run_model"):
        count_action(req, {"name": name})
    assert req == {"probes": 2, "notes": 1, "sources": 1, "lookups": 2}


def test_geometry_evidence_excludes_node_names_and_free_text():
    from tools.review_cad_pairs import failed_measurements, run_category

    result = {
        "error": "Geometry mismatch",
        "failures": [
            {
                "feature": "seat.slot_center_y",
                "actual": 48,
                "expected": 52,
                "node": "private",
            },
            {"feature": "private", "actual": 8},
            {"feature": "instances", "actual": "private", "expected": 5},
        ],
    }
    assert run_category(result) == "geometry"
    assert failed_measurements(result) == [
        {"feature": "seat.slot_center_y", "actual": 48, "expected": 52},
        {"feature": "instances", "expected": 5},
    ]


def test_recovery_receipts_preserve_outcomes_and_request_accounting():
    from tools.compare_infra import summarize
    from tools.review_cad_pairs import UCP_RECOVERY, profile, read

    rows = read(UCP_RECOVERY / "trials.json")
    summary = summarize(rows, cases=("ucp",))
    assert summary[0]["attempts"] + summary[1]["attempts"] <= 192
    for row in rows:
        cost = profile(row)
        if cost["tokens_after_valid"] is not None:
            assert (
                cost["tokens_to_first_valid"] + cost["tokens_after_valid"]
                == row["total_tokens"]
            )
        if not row["verified"]:
            assert (
                cost["tokens_after_valid"] is None and not cost["first_valid_request"]
            )
        if row["verified"]:
            assert (
                cost["first_source_request"]
                <= cost["first_whole_request"]
                <= cost["first_valid_request"]
            )
        with pytest.raises(ValueError, match="lookup count"):
            profile(dict(row, lookups=row["lookups"] + 1))


def test_recovery_keeps_the_unchanged_assembly_as_a_checkpoint():
    from tools.review_cad_pairs import UCP_RECOVERY, digest, read

    rows = read(UCP_RECOVERY / "trials.json")
    row = next(r for r in rows if r["trial"] == "ucp-1-0")
    assert not row["verified"] and not row["delivered"]
    whole, component = row["runs"][-2:]
    assert whole["ok"] and not whole["component"]
    assert component["ok"] and component["component"]
    assert whole["source_sha256"] == component["source_sha256"]
    assert (
        whole["sha256"]
        == row["checkpoint_sha256"]
        == digest(UCP_RECOVERY / "ucp-1-0.checkpoint.step")
    )
    assert not (UCP_RECOVERY / "ucp-1-0.step").exists()


def test_recovery_archive_distinguishes_constraint_conflicts_from_missing_dof():
    from tools.review_cad_pairs import UCP_RECOVERY, read

    rows = read(UCP_RECOVERY / "trials.json")
    row = next(r for r in rows if r["trial"] == "ucp-2-0")
    failures = [r for r in row["runs"] if r["category"] == "sketch_solve"]
    assert failures[0]["conflicting"]
    assert [r["remaining_dof"] for r in failures[1:]] == [2, 2, 1, 1]
    assert row["runs"][-1]["category"] == "connector_type"
    assert row["attempts"] == row["limit"] and not row["delivered"]


@pytest.mark.parametrize("arm", [0, 1])
def test_delivery_trial_fixes_guidance_and_timeout(tmp_path, monkeypatch, arm):
    import os

    from simplecadapi.editor import direct_chat
    from tools import bench_linkage_chat

    monkeypatch.setattr(bench, "controls", lambda: {"limit": 32})
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    monkeypatch.setenv("SCA_AGENT_AUTO_DELIVERY", str(1 - arm))
    monkeypatch.setenv("SCA_AGENT_TIMEOUT_SECONDS", "41")
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")

    def connect(root, base, model):
        assert not root.exists()
        client = direct_chat.DirectChat(root, base, model, "fixture")
        client._http.open = Mock(side_effect=AssertionError("unexpected network"))
        return client

    def fake_turn(client, thread, turn, prompt, dest):
        assert os.environ["SCA_AGENT_ASSEMBLY_HINTS"] == "1"
        assert os.environ["SCA_AGENT_AUTO_DELIVERY"] == str(arm)
        assert os.environ["SCA_AGENT_TIMEOUT_SECONDS"] == "240"
        assert os.environ["SCA_AGENT_EXECUTION"] == "docker"
        dest.mkdir()
        return {"delivered": False, "attempts": 1, "elapsed_s": 1}

    monkeypatch.setattr(direct_chat, "connect_direct", connect)
    monkeypatch.setattr(bench_linkage_chat, "run_turn", fake_turn)
    trial = f"ucp-1-{arm}"
    bench.run_one(tmp_path, trial, bench.trial_settings(True))
    meta = json.loads((tmp_path / trial / "meta.json").read_bytes())
    assert meta["comparison"] == "auto_delivery" and meta["hints"] == "1"
    assert meta["auto_delivery"] == str(arm)


def test_delivery_flag_requires_assembly(monkeypatch, tmp_path):
    dest = tmp_path / "batch"
    monkeypatch.setattr(
        sys,
        "argv",
        ["bench", "--batch", "plate", "--compare-delivery", "--output", str(dest)],
    )
    with pytest.raises(SystemExit):
        bench.main()
    assert not dest.exists()


def test_delivery_accounting_excludes_unmatched_and_incomplete_pairs():
    from tools.review_cad_pairs import UCP_RECOVERY, delivery_costs, read

    rows = read(UCP_RECOVERY / "trials.json")
    for row in rows:
        row.update(
            comparison="auto_delivery",
            hints_fixed="1",
            timeout_s=240,
            auto_delivery=str(row["arm"]),
        )
        row["host"]["auto_delivered"] = False
    totals = delivery_costs(rows)
    assert totals[0]["matched_pairs"] == totals[1]["token_pairs"] == 1
    assert totals[0]["tokens_after_valid"] == 203015
    assert totals[1]["tokens_after_valid"] == 193572
    assert totals[0]["requests_after_valid"] == 2
    trial = next(r for r in rows if r["trial"] == "ucp-3-1")
    trial["auto_delivery"] = "0"
    with pytest.raises(ValueError, match="controls"):
        delivery_costs(rows)
    trial["auto_delivery"] = "1"
    trial["missing_usage"] += 1
    for key, value in trial["requests"][0].pop("usage").items():
        trial[key] -= value
    totals = delivery_costs(rows)
    assert totals[1]["token_pairs"] == 0 and totals[1]["matched_pairs"] == 1
    assert (
        totals[0]["tokens_after_valid"] is None
        and totals[1]["tokens_after_valid"] is None
    )
    assert totals[0]["elapsed_after_valid_s"] == pytest.approx(24.766)


def test_host_pass_counts_later_source_edits_without_certifying_replaced_step():
    from tools.review_cad_pairs import host_closeout

    row = {
        "runs": [],
        "requests": [
            {"usage": {"total_tokens": 19}},
            {"usage": {"total_tokens": 42}, "sources": 1},
        ],
        "delivered": True,
        "step_sha256": "new",
    }
    assert host_closeout(row) is None
    run = {
        "request": 1,
        "seconds": 12,
        "host_pass": True,
        "component": False,
        "ok": True,
        "sha256": "old",
    }
    row["runs"].append(run)
    assert host_closeout(row) == {
        "request": 1,
        "seconds": 12,
        "matches_delivery": False,
        "later_requests": 1,
        "later_tokens": 42,
        "later_source_writes": 1,
    }
    del row["requests"][1]["usage"]
    assert host_closeout(row)["later_tokens"] is None
    run["component"] = True
    with pytest.raises(ValueError, match="whole build"):
        host_closeout(row)


def test_paid_auto_delivery_preserves_failures_and_closeout_costs():
    from tools.review_cad_pairs import UCP_DELIVERY, delivery_costs, read

    rows = read(UCP_DELIVERY / "trials.json")
    costs = delivery_costs(rows)
    assert sum(r["attempts"] for r in rows) == 99
    assert sum(r["total_tokens"] for r in rows) == 5469817
    assert sum(r["missing_usage"] for r in rows) == 2
    assert sum(r["verified"] for r in rows) == 4
    assert costs[0]["matched_pairs"] == costs[1]["token_pairs"] == 2
    assert costs[0]["requests_after_valid"] == 4
    assert costs[0]["tokens_after_valid"] == 389533
    assert costs[0]["after_host_pass"]["ucp-1-0"]["later_tokens"] == 609001
    assert costs[1]["requests_after_valid"] == costs[1]["tokens_after_valid"] == 0
    assert costs[1]["auto_delivered"] == 2
    for row in rows:
        if row["pair"] == 3:
            assert not row["delivered"] and not row["runs"]
            assert row["missing_usage"] == 1
            assert row["requests"][-1]["failure"] == "incomplete_response"
            assert row["host"]["saved_draft_files"] == (0 if row["arm"] else 2)
        else:
            assert row["verified"]
            assert row["host"]["checks"] == row["host"]["passed"] == 72
    control = next(r for r in rows if r["trial"] == "ucp-1-0")
    control["host"]["auto_delivered"] = True
    with pytest.raises(ValueError, match="Inconsistent automatic delivery"):
        delivery_costs(rows)


def test_stream_retest_keeps_distinct_coverage_and_repair_evidence():
    from tools.review_cad_pairs import UCP_DELIVERY, delivery_costs, read

    original = {r["trial"]: r for r in read(UCP_DELIVERY / "trials.json")}
    rows = read(EVIDENCE / "infra/stream-retest/trials.json")
    by_name = {r["trial"]: r for r in rows}
    assert by_name.keys() == original.keys()
    for name, row in by_name.items():
        previous = original[name]
        for key in (
            "model",
            "image",
            "prompt",
            "limit",
            "hints_fixed",
            "auto_delivery",
            "timeout_s",
        ):
            assert row[key] == previous[key]
        assert row["runtime"] != previous["runtime"]
    costs = delivery_costs(rows)
    assert sum(r["verified"] for r in rows) == 6
    assert sum(r["attempts"] for r in rows) == 111
    assert sum(r["total_tokens"] for r in rows) == 7151257
    assert all(not r["missing_usage"] and not r["retries"] for r in rows)
    assert all(not q.get("failure") for r in rows for q in r["requests"])
    assert costs[1]["auto_delivered"] == 2
    assert costs[0]["tokens_after_valid"] == 557794
    assert costs[1]["tokens_after_valid"] == 372698
    first = by_name["ucp-1-1"]
    (sketch,) = [r for r in first["runs"] if r["category"] == "sketch_solve"]
    assert (
        sketch["feedback"]
        and sketch["remaining_dof"] == 2
        and sketch["constraints"] == 9
    )
    assert any(
        r["request"] > sketch["request"]
        and r["entry_index"] == sketch["entry_index"]
        and r["component"]
        and r["ok"]
        for r in first["runs"]
    )
    second = by_name["ucp-2-1"]
    assert second["verified"] and second["host"]["has_motion"]
    assert (
        second["host"]["unverified_count"] == 2 and not second["host"]["full_coverage"]
    )
    assert not second["host"]["auto_delivered"]
    assert (
        sum(r["category"] == "feature_output" for r in by_name["ucp-2-0"]["runs"]) == 2
    )
