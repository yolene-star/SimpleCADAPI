"""A single-task HTTP attempt ceiling shared by the runner and agent."""

from contextlib import contextmanager
import json
import time

from simplecadapi.editor.physpace import CloudError


@contextmanager
def attempt_limit(client, directory, limit=32):
    """Reserve one durable slot before each call, including transport retries."""
    if not 0 <= limit <= 32:
        raise ValueError("Invalid task allowance")
    directory.mkdir(parents=True, exist_ok=True)
    old = client._agent_request
    count = len(list(directory.glob("attempt-*.json")))
    if client.remaining_attempts is not None:
        raise ValueError("Budget already configured")

    def left():
        return max(0, limit - count)

    def send(payload):
        nonlocal count
        if not left():
            raise CloudError("AGENT_STEP_LIMIT")
        path = directory / f"attempt-{count + 1:02}.json"
        with path.open("x", encoding="utf8") as f:
            json.dump({"reserved": True}, f)
        count += 1
        started = time.monotonic()
        event = {"reserved": True}
        usage = None
        try:
            reply = old(payload)
            event["response"] = True
            usage = reply.get("usage")
            return reply
        except Exception as exc:
            event["error"] = type(exc).__name__
            usage = getattr(exc, "usage", None)
            raise
        finally:
            from simplecadapi.editor.local_agent import token_usage
            event["seconds"] = round(time.monotonic() - started, 4)
            event["usage"] = token_usage(usage)
            path.write_text(json.dumps(event), encoding="utf8")

    client.remaining_attempts = left
    client._agent_request = send
    try:
        yield left
    finally:
        client._agent_request = old
        client.remaining_attempts = None
