"""Local conversations backed by an OpenAI-compatible Responses endpoint."""

import getpass
import hashlib
import json
import os
import socket
import sqlite3
import ssl
import threading
import uuid
import warnings
from contextlib import closing
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from . import deepseek_credentials
from .physpace import CloudError, _NoRedirect, field, identifier


def endpoint(value):
    base = value.strip().rstrip("/")
    url = urlsplit(base)
    if (
        not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or "\\" in base
        or not base.isascii()
        or not base.isprintable()
        or url.scheme != "https"
        and not (
            url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}
        )
    ):
        raise ValueError("Use an HTTPS base URL or a local loopback proxy")
    return base


def connect_direct(root, base, model):
    base = endpoint(base)
    key = deepseek_credentials.load(base)
    if key is None:
        key = _prompt_key(base, model)
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("Invalid API key")
    return DirectChat(root, base, model, key)


def _prompt_key(base, model):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(f"API key for {base} ({model}): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("Use an interactive terminal") from None


def _connection_code(exc):
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "TLS_CERTIFICATE_ERROR"
    if isinstance(reason, ssl.SSLError):
        return "TLS_CONNECTION_ERROR"
    if isinstance(reason, socket.gaierror):
        return "DNS_ERROR"
    if isinstance(reason, TimeoutError):
        return "CONNECTION_TIMEOUT"
    return "CONNECTION_FAILED"


def _events(response):
    from .response_stream import events
    return events(response)


def _deltas(response):
    from .response_stream import bounded_deltas
    return bounded_deltas(_raw_deltas(response))


def _raw_deltas(response):
    text_seen = summary_seen = False
    for event in _events(response):
        kind = event.get("type")
        if "error" in event or kind in ("response.failed", "response.incomplete", "error"):
            raise CloudError("INCOMPLETE_RESPONSE")
        if "choices" in event:
            if event.get("model"):
                yield {"model": event["model"]}
            for choice in event["choices"][:1]:
                delta = choice.get("delta", {})
                if delta.get("reasoning_content"):
                    yield {"reasoning": delta["reasoning_content"]}
                if delta.get("content"):
                    yield {"text": delta["content"]}
                if choice.get("finish_reason") == "stop":
                    return
            continue
        if kind in ("response.output_text.delta", "response.refusal.delta"):
            if event.get("delta"):
                text_seen = True
                yield {"text": event["delta"]}
        elif kind in ("response.reasoning_summary_text.delta", "response.reasoning_text.delta"):
            if event.get("delta"):
                summary_seen = True
                yield {"reasoning": event["delta"]}
        elif kind in ("response.created", "response.completed"):
            result = event["response"]
            if result.get("model"):
                yield {"model": result["model"]}
            if kind != "response.completed":
                continue
            if result.get("status", "completed") != "completed" or result.get("error"):
                raise CloudError("INCOMPLETE_RESPONSE")
            if result.get("choices"):
                choice = result["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise CloudError("INCOMPLETE_RESPONSE")
                if choice["message"].get("reasoning_content"):
                    yield {"reasoning": choice["message"]["reasoning_content"]}
                yield {"text": choice["message"]["content"]}
                return
            for item in result.get("output", []):
                if item.get("type") == "reasoning" and not summary_seen:
                    for part in item.get("summary", []):
                        if part.get("text"):
                            yield {"reasoning": part["text"]}
                if item.get("type") == "message" and not text_seen:
                    for part in item.get("content", []):
                        if part.get("type") == "output_text":
                            yield {"text": part["text"]}
            return
    raise CloudError("INCOMPLETE_RESPONSE")


class DirectChat:
    def __init__(self, root, base, model, key):
        self.root = root
        self.on_model = None
        self.remaining_attempts = None  # Optional read-only balance supplied by the runner.
        self.base = endpoint(base)
        self.model = model
        self._key = key
        self._http = build_opener(_NoRedirect())
        self._lock = threading.Lock()
        folder = root / ".sca-editor" / "chat"
        folder.mkdir(parents=True, exist_ok=True)
        scope = hashlib.sha256(json.dumps([self.base, model]).encode()).hexdigest()
        self.db = folder / (scope + ".sqlite3")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,title TEXT,rows TEXT)"
            )

    def for_workspace(self, root):
        client = DirectChat(root, self.base, self.model, self._key)
        client.remaining_attempts = self.remaining_attempts
        return client

    def _agent_request(self, payload):
        req = Request(self.base + "/chat/completions", data=json.dumps(payload).encode(), headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + self._key})
        from .response_stream import ResponseError, agent_timeout, completion

        try:
            with self._http.open(req, timeout=agent_timeout()) as response:
                return completion(response)
        except HTTPError as exc:
            with exc:
                raise CloudError(f"HTTP {exc.code}") from None
        except OSError as exc:
            raise CloudError(_connection_code(exc)) from None
        except HTTPException:
            # A disconnect before the first response header does not prove
            # the server never received this potentially billable POST.
            raise ResponseError("INCOMPLETE_RESPONSE", None, "open", cause="http_interruption") from None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise CloudError("INVALID_RESPONSE") from None

    def _generate(self, rows, text):
        messages = [
            {"role": m["role"], "content": m["parts"][0]["content"]["text"]}
            for m in rows
        ]
        messages.append({"role": "user", "content": text})
        instructions = ("You are a CAD assistant for SimpleCADAPI. You can suggest changes "
                        "but cannot access or edit files. Reply in the user's language.")
        payload = {"model": self.model, "stream": True, "store": False,
                   "input": messages, "instructions": instructions}

        def post(path, body):
            req = Request(self.base + path, data=json.dumps(body).encode(), headers={
                "Content-Type": "application/json", "Accept": "text/event-stream",
                "Authorization": "Bearer " + self._key,
            })
            return self._http.open(req, timeout=120)

        try:
            try:
                resp = post("/responses", payload)
            except HTTPError as exc:
                with exc:
                    if exc.code not in (404, 405) or urlsplit(self.base).hostname != "api.deepseek.com":
                        raise
                resp = post("/chat/completions", {
                    "model": self.model, "stream": True,
                    "messages": [{"role": "system", "content": instructions}, *messages],
                })
            with resp:
                yield from _deltas(resp)
        except HTTPError as exc:
            with exc:
                raise CloudError(f"HTTP {exc.code}") from None
        except OSError as exc:
            raise CloudError(_connection_code(exc)) from None
        except HTTPException:
            raise CloudError("INCOMPLETE_RESPONSE") from None
        except (ValueError, TypeError, KeyError, AttributeError, IndexError):
            raise CloudError("INVALID_RESPONSE") from None

    def _reply(self, rows, text):
        chunks = list(self._generate(rows, text))
        return ("".join(c.get("text", "") for c in chunks),
                next((c["model"] for c in reversed(chunks) if "model" in c), None))

    def stream(self, body):
        key = identifier(body.get("thread"))
        mid = identifier(body.get("client_message_id"))
        text = field(body, "text", 16000)
        if "plate_png" in body and body.get("agent_mode") is not True:
            raise CloudError("INVALID_REQUEST")
        if not self._lock.acquire(blocking=False):
            raise CloudError("BUSY")
        try:
            with closing(sqlite3.connect(self.db)) as db:
                rows = self._rows(db, key)
            if any(m["id"] == mid for m in rows):
                yield {"done": True}
                return
            answer, reasoning, model, tool_parts = [], [], None, []
            if body.get("agent_mode") is True:
                from .local_agent import generate
                from .task_trace import Trace, traced
                trace = Trace(self, key, mid, text)
                if "plate_png" in body:
                    from .image_plate import read_plate
                    try:
                        trace.image_plate = read_plate(text, body["plate_png"])
                    except ValueError as error:
                        trace.image_plate = {"question": str(error)}
                if os.environ.get("SCA_AGENT_EXECUTION") == "docker":
                    from .model_worker import isolated_turn
                    chunks = isolated_turn(self, key, trace, rows, text)
                else:
                    chunks = generate(self, rows, text, trace=trace)
                chunks = traced(chunks, trace)
            else:
                chunks = self._generate(rows, text)
            for chunk in chunks:
                if not all(isinstance(value, str) for value in chunk.values()):
                    raise CloudError("INVALID_RESPONSE")
                if "tool" in chunk:
                    event = json.loads(chunk["tool"])
                    if event["state"] != "running":
                        tool_parts.append({"type": "tool", "state": event["state"], "content": event})
                if "model" in chunk:
                    if chunk["model"] == model:
                        continue
                    model = chunk["model"]
                if "text" in chunk:
                    answer.append(chunk["text"])
                if "reasoning" in chunk:
                    reasoning.append(chunk["reasoning"])
                yield chunk
            reply = "".join(answer)
            if not reply:
                raise CloudError("INCOMPLETE_RESPONSE")
            for role, content in (("user", text), ("assistant", reply)):
                parts = [{"type": "text", "state": "completed", "content": {"text": content}}]
                if role == "assistant":
                    parts.extend(tool_parts)
                if role == "assistant" and reasoning:
                    parts.append({"type": "reasoning", "state": "completed",
                                  "content": {"text": "".join(reasoning)}})
                rows.append({"id": mid if role == "user" else uuid.uuid4().hex,
                             "role": role, "seq": len(rows) + 1, "status": "completed",
                             "model_name": model if role == "assistant" else None, "parts": parts})
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("UPDATE threads SET rows=? WHERE id=?", (json.dumps(rows), key))
            yield {"done": True, "items": rows[-2:]}
        finally:
            self._lock.release()

    def execute(self, action, body):
        if action == "send":
            for _ in self.stream(body):
                pass
            return {"queued": False}
        with closing(sqlite3.connect(self.db)) as db, db:
            if action == "threads":
                return {
                    "direct": self.model,
                    "next_cursor": None,
                    "items": [
                        {"id": i, "title": t}
                        for i, t in db.execute(
                            "SELECT id,title FROM threads ORDER BY rowid DESC"
                        )
                    ],
                }
            if action == "create":
                key = "direct_" + uuid.uuid4().hex
                title = field(body, "title", 100)
                db.execute("INSERT INTO threads VALUES(?,?,?)", (key, title, "[]"))
                return {"id": key, "title": title}
            key = identifier(body.get("thread"))
            if action == "messages":
                after = body.get("after", 0)
                if type(after) is not int or after < 0:
                    raise ValueError
                return {"items": self._rows(db, key)[after:], "next_after_seq": None}
            raise ValueError

    @staticmethod
    def _rows(db, key):
        row = db.execute("SELECT rows FROM threads WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("Unknown conversation")
        return json.loads(row[0])
