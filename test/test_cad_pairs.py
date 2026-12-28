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
