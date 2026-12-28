import hashlib
import json
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply, route
from test_plate_requirements import setup, send
from tools.check_submission import SUBMISSION, verify_archive, verify_configuration


def test_archive_rejects_edit():
    raw = b'{"tools":[]}'
    digest = hashlib.sha256(raw).hexdigest()
    verify_archive(raw, digest, "archive")
    with pytest.raises(ValueError, match="archive"):
        verify_archive(raw + b" ", digest, "archive")


def test_live_configuration_matches_real_payload(tmp_path):
    config = verify_configuration(SUBMISSION)
    client, thread = setup(tmp_path)
    client._agent_request = Mock(side_effect=[route(), reply(text="Done")])
    send(client, thread, "创建一个圆柱", "a")
    calls = client._agent_request.call_args_list
    assert len(calls) == 2
    for call, phase in zip(calls, ("initial", "selected")):
        payload = call.args[0]
        assert payload["messages"][0]["content"] == config["system"]
        assert payload["tools"] == config[phase]


@pytest.mark.parametrize("file", ["agent.json", "flange/flange.py", "flange/model.step",
                                  "agent-current.json", "../evidence/flange-live.json"])
def test_reject_mixed_submission(tmp_path, file):
    import shutil
    dest = tmp_path / "submission"
    shutil.copytree(SUBMISSION, dest)
    (tmp_path / "evidence").mkdir()
    shutil.copy(SUBMISSION.parent / "evidence/flange-live.json", tmp_path / "evidence")
    (dest / file).write_bytes(b"changed")
    with pytest.raises(ValueError, match="mismatch"):
        verify_configuration(dest)
