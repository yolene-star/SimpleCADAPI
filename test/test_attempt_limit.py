import json
from unittest.mock import Mock

import pytest
from simplecadapi.editor.physpace import CloudError
from tools.attempt_limit import attempt_limit
from test_plate_requirements import setup


def test_attempts_survive_retry_and_reload(tmp_path):
    client, _ = setup(tmp_path / "model")
    request = Mock(side_effect=[CloudError("INCOMPLETE_RESPONSE"), {}])
    client._agent_request = request
    path = tmp_path / "slots"
    with attempt_limit(client, path, 2) as left:
        with pytest.raises(CloudError):
            client._agent_request({})
        assert left() == 1
        client._agent_request({})
        assert left() == 0
    with attempt_limit(client, path, 2) as left:
        assert left() == 0
        with pytest.raises(CloudError):
            client._agent_request({})
    assert request.call_count == 2
    assert json.loads((path / "attempt-01.json").read_text())["usage"] is None
    assert client._agent_request is request
