"""Local conversations backed by an OpenAI-compatible Responses endpoint."""

import getpass
import hashlib
import json
import sqlite3
import threading
import uuid
import warnings
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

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
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass(f"API key for {base} ({model}): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("Use an interactive terminal") from None
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("Invalid API key")
    return DirectChat(root, base, model, key)


class DirectChat:
    def __init__(self, root, base, model, key):
        self.base = endpoint(base)
        self.model = model
        self._key = key
        self._http = build_opener(_NoRedirect())
        self._lock = threading.Lock()
        folder = root / ".sca-editor" / "chat"
        folder.mkdir(parents=True, exist_ok=True)
        scope = hashlib.sha256(json.dumps([self.base, model]).encode()).hexdigest()
        self.db = folder / (scope + ".sqlite3")
        with sqlite3.connect(self.db) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,title TEXT,rows TEXT)"
            )

    def _reply(self, rows, text):
        messages = [
            {"role": m["role"], "content": m["parts"][0]["content"]["text"]}
            for m in rows
        ]
        messages.append({"role": "user", "content": text})
        payload = {
            "model": self.model,
            "input": messages,
            "store": False,
            "stream": False,
            "instructions": "You are a CAD assistant for SimpleCADAPI. You can suggest changes but cannot access or edit files. Reply in the user's language.",
        }
        req = Request(
            self.base + "/responses",
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self._key,
            },
        )
        try:
            with self._http.open(req, timeout=120) as resp:
                data = json.loads(resp.read(8388608))
            answer = "\n".join(
                p["text"]
                for item in data.get("output", [])
                if item.get("type") == "message"
                for p in item["content"]
                if p.get("type") == "output_text"
            )
            if not answer or data.get("status", "completed") != "completed":
                raise CloudError("INCOMPLETE_RESPONSE")
            return answer, data.get("model") or None
        except HTTPError as exc:
            with exc:
                raise CloudError(f"HTTP {exc.code}") from None
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise CloudError("CONNECTION_OR_RESPONSE_ERROR") from None

    def execute(self, action, body):
        with sqlite3.connect(self.db) as db:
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
            if action != "send":
                raise ValueError
            if not self._lock.acquire(blocking=False):
                raise CloudError("BUSY")
            try:
                rows = self._rows(db, key)
                mid = identifier(body.get("client_message_id"))
                if any(m["id"] == mid for m in rows):
                    return {"queued": False}
                text = field(body, "text", 16000)
                reply, actual = self._reply(rows, text)
                for role, content in (("user", text), ("assistant", reply)):
                    rows.append(
                        {
                            "id": mid if role == "user" else uuid.uuid4().hex,
                            "role": role,
                            "seq": len(rows) + 1,
                            "status": "completed",
                            "model_name": actual if role == "assistant" else None,
                            "parts": [
                                {
                                    "type": "text",
                                    "state": "completed",
                                    "content": {"text": content},
                                }
                            ],
                        }
                    )
                db.execute(
                    "UPDATE threads SET rows=? WHERE id=?", (json.dumps(rows), key)
                )
                db.commit()
                return {"queued": False}
            finally:
                self._lock.release()

    @staticmethod
    def _rows(db, key):
        row = db.execute("SELECT rows FROM threads WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("Unknown conversation")
        return json.loads(row[0])
