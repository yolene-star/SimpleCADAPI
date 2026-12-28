"""Bound response framing separately from generated text and tool arguments."""

from __future__ import annotations

import io
import json
import os
from http.client import HTTPException, IncompleteRead

from .physpace import CloudError

MAX_WIRE_BYTES = 64 << 20
MAX_EVENT_BYTES = 8 << 20
MAX_CONTENT_BYTES = 8 << 20
MAX_CALLS = 32


def agent_timeout():
    """Per socket operation, not a deadline for the entire generation."""
    try:
        seconds = int(os.environ.get("SCA_AGENT_TIMEOUT_SECONDS", "240"))
    except ValueError:
        return 240
    return seconds if 1 <= seconds <= 600 else 240


class _BetweenEvents(Exception):
    pass


class ResponseError(CloudError):
    """The host can record a failed request without logging provider content."""

    def __init__(self, code, usage, phase="stream", **details):
        super().__init__(code)
        self.usage = usage
        self.phase = phase
        self.diagnostics = {
            "phase": phase,
            "usage_received": usage is not None,
            **details,
        }


def events(response, *, track_boundary=False):
    """Decode multiline SSE and plain JSON with bounded reads, including keepalives."""
    remaining = MAX_WIRE_BYTES
    data = bytearray()
    while True:
        try:
            line = response.readline(min(remaining, MAX_EVENT_BYTES) + 1)
        except (TimeoutError, IncompleteRead, ConnectionError) as exc:
            if not track_boundary or data or getattr(exc, "partial", None):
                raise
            raise _BetweenEvents from exc
        remaining -= len(line)
        if remaining < 0 or len(line) > MAX_EVENT_BYTES:
            raise CloudError("RESPONSE_TOO_LARGE")
        if line.lstrip().startswith(b"{") and not data:
            limit = min(remaining, MAX_EVENT_BYTES - len(line))
            rest = response.read(limit + 1)
            if len(rest) > limit:
                raise CloudError("RESPONSE_TOO_LARGE")
            yield {"type": "response.completed", "response": json.loads(line + rest)}
            return
        if line.startswith(b"data:"):
            fragment = line[5:].removeprefix(b" ").rstrip(b"\r\n")
            if data:
                data.append(10)
            if len(data) + len(fragment) > MAX_EVENT_BYTES:
                raise CloudError("RESPONSE_TOO_LARGE")
            data.extend(fragment)
        elif not line.strip() and data:
            if data.strip() == b"[DONE]":
                return "done"
            try:
                item = json.loads(data)
            except ValueError:
                if track_boundary and not line:
                    raise IncompleteRead(bytes(data)) from None
                raise
            data.clear()
            yield item
        if not line:
            return


def token_usage(value):
    """Keep provider counters only. Missing or malformed usage is not zero."""
    if not isinstance(value, dict):
        return None
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    if any(type(value.get(k)) is not int or value[k] < 0 for k in keys):
        return None
    return {k: value[k] for k in keys}


class _Content:
    def __init__(self):
        self.size = 0

    def count(self, text):
        if not isinstance(text, str):
            raise CloudError("INVALID_RESPONSE")
        self.size += len(text.encode("utf8"))
        if self.size > MAX_CONTENT_BYTES:
            raise CloudError("RESPONSE_TOO_LARGE")
        return text


def bounded_deltas(chunks):
    """Apply the same text limit to read-only chat as to agent responses."""
    meter = _Content()
    for chunk in chunks:
        for key in ("text", "reasoning"):
            if key in chunk:
                meter.count(chunk[key])
        yield chunk


class _ChatMessage:
    """Accumulate fragments in linear time. No calls leave the decoder before finish."""

    def __init__(self):
        self.meter = _Content()
        self.text = io.StringIO()
        self.reasoning = io.StringIO()
        self.calls = {}
        self.finish = None

    def add(self, choice):
        if self.finish is not None:
            # Some usage-only trailers include an empty choice.
            if (
                not choice.get("delta")
                and not choice.get("finish_reason")
                and "message" not in choice
            ):
                return
            raise CloudError("INVALID_RESPONSE")
        whole = "message" in choice
        delta = choice["message"] if whole else choice.get("delta", {})
        if whole and (delta.get("role") != "assistant" or self.meter.size):
            raise CloudError("INVALID_RESPONSE")
        count = self.meter.count
        for key, target in (
            ("content", self.text),
            ("reasoning_content", self.reasoning),
        ):
            if delta.get(key) is not None:
                target.write(count(delta[key]))
        for n, part in enumerate(delta.get("tool_calls") or []):
            index = n if whole else part["index"]
            if type(index) is not int or not 0 <= index < MAX_CALLS:
                raise CloudError("INVALID_RESPONSE")
            if index not in self.calls:
                self.calls[index] = {
                    "id": "",
                    "name": io.StringIO(),
                    "arguments": io.StringIO(),
                }
            call = self.calls[index]
            if part.get("id"):
                call["id"] = count(part["id"])
            fn = part.get("function") or {}
            for key in ("name", "arguments"):
                if fn.get(key) is not None:
                    call[key].write(count(fn[key]))
        self.finish = choice.get("finish_reason")
        if whole and self.finish is None and not self.calls:
            # Some non-streaming gateways omit finish_reason on plain text.
            self.finish = "stop"

    def decoded_calls(self):
        """Validate each call, retaining no partial batch for execution."""
        seen = set()
        for index in range(len(self.calls)):
            call = self.calls.get(index)
            if (
                not call
                or not call["id"]
                or call["id"] in seen
                or not call["name"].tell()
            ):
                raise CloudError("INVALID_RESPONSE")
            seen.add(call["id"])
            function = {k: call[k].getvalue() for k in ("name", "arguments")}
            if not isinstance(json.loads(function["arguments"]), dict):
                raise CloudError("INVALID_RESPONSE")
            yield {"id": call["id"], "type": "function", "function": function}

    def diagnostics(self):
        complete = 0
        try:
            for _ in self.decoded_calls():
                complete += 1
        except (CloudError, ValueError, RecursionError):
            pass
        finish = self.finish
        if finish not in (None, "stop", "length", "tool_calls", "content_filter"):
            finish = "other"
        return {
            "finish_reason": finish,
            "calls_seen": len(self.calls),
            "complete_calls": complete,
        }

    def build(self):
        if self.finish not in ("stop", "tool_calls"):
            raise CloudError("INCOMPLETE_RESPONSE")
        message = {"role": "assistant", "content": self.text.getvalue()}
        if self.reasoning.tell():
            message["reasoning_content"] = self.reasoning.getvalue()
        if self.finish == "tool_calls" and not self.calls:
            raise CloudError("INVALID_RESPONSE")
        if self.calls:
            message["tool_calls"] = list(self.decoded_calls())
        return message


def completion(response):
    """Read usage trailers even after a length stop. Never replay a consumed reply."""
    collector = _ChatMessage()
    model = usage = None
    phase = "first_event"
    stream = iter(events(response, track_boundary=True))
    received = 0
    cause = None
    try:
        while True:
            try:
                event = next(stream)
            except StopIteration as end:
                cause = end.value or "eof"
                break
            except _BetweenEvents as gap:
                if collector.finish not in ("stop", "tool_calls"):
                    raise gap.__cause__
                key = (
                    "stream_timeout"
                    if isinstance(gap.__cause__, TimeoutError)
                    else "stream_interruption"
                )
                # Only the optional trailer is missing. build validates the
                # entire batch, including every tool's JSON, before release.
                return {
                    "model": model,
                    "choices": [{"message": collector.build()}],
                    "usage": usage,
                    key: "trailer",
                }
            received += 1
            phase = "stream"
            if event.get("type") == "response.completed":
                event = event["response"]
            usage = token_usage(event.get("usage")) or usage
            if event.get("error") or event.get("type") in ("response.failed", "error"):
                raise CloudError("INVALID_RESPONSE")
            if (
                event.get("status") == "incomplete"
                or event.get("type") == "response.incomplete"
            ):
                cause = "provider_incomplete"
                raise CloudError("INCOMPLETE_RESPONSE")
            model = event.get("model") or model
            for choice in event.get("choices", [])[:1]:
                collector.add(choice)
            if collector.finish is not None:
                phase = "trailer"
        return {
            "model": model,
            "choices": [{"message": collector.build()}],
            "usage": usage,
        }
    except (
        CloudError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
        HTTPException,
        OSError,
    ) as exc:
        if isinstance(exc, CloudError):
            code = str(exc)
        elif isinstance(exc, OSError):
            from .direct_chat import _connection_code

            code = _connection_code(exc)
        elif isinstance(exc, HTTPException):
            code = "INCOMPLETE_RESPONSE"
        else:
            code = "INVALID_RESPONSE"
        if isinstance(exc, HTTPException):
            cause = "http_interruption"
        elif isinstance(exc, OSError):
            cause = "timeout" if isinstance(exc, TimeoutError) else "transport"
        elif code == "INCOMPLETE_RESPONSE" and collector.finish == "length":
            cause = "length"
        elif code != "INCOMPLETE_RESPONSE":
            cause = "limit" if code == "RESPONSE_TOO_LARGE" else "invalid_data"
        raise ResponseError(
            code,
            usage,
            phase,
            cause=cause,
            events_received=received,
            **collector.diagnostics(),
        ) from None
