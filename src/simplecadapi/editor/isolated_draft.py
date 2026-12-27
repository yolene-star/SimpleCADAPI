"""One explicitly resumable, Python-only delta per isolated conversation."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

from ..versioning.store import atomic_write, safe_path

RESTORE = re.compile(r"恢复失败草稿(?:[，,：:\s]+(.*))?[。！!]?", re.DOTALL)
DISCARD = re.compile(r"丢弃失败草稿[。！!]?")


def prompt_id(text):
    return hashlib.sha256(text.encode()).hexdigest()


def original_request(rows, request_id):
    """Recover the user's acceptance targets without duplicating prompts on disk."""
    for row in reversed(rows):
        if row["role"] == "user":
            text = row["parts"][0]["content"]["text"]
            if prompt_id(text) == request_id:
                return text
    return ""


def _baseline(path, files):
    # Bind even a first-turn draft to its own thread and original workspace.
    digest = hashlib.sha256(path.parent.name.encode())
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0")
        digest.update(data.encode() + b"\0")
    return digest.hexdigest()


def save(path, before, after, request_id):
    files = {name: data for name, data in after.items() if before.get(name) != data}
    if files:
        draft = {"base": _baseline(path, before), "request": request_id, "files": files}
        atomic_write(path, json.dumps(draft).encode())
    return len(files)


def load(path: Path, before, stage, limit):
    """Validate on read. A draft cannot supply its own base, paths or acceptance."""
    if not path.is_file() or path.stat().st_size > 2 * limit:
        raise ValueError("Invalid draft size")
    draft = json.loads(path.read_bytes())
    if not isinstance(draft, dict) or draft.get("base") != _baseline(path, before):
        raise ValueError("Changed draft baseline")
    files = draft.get("files")
    if (
        not isinstance(files, dict)
        or not files
        or not isinstance(draft.get("request"), str)
    ):
        raise ValueError("Invalid draft")
    if len(before.keys() | files.keys()) > 1024:
        raise ValueError("Too many draft files")
    for name, data in files.items():
        safe_path(stage, name)
        if (
            not name.endswith(".py")
            or not isinstance(data, str)
            or any(
                p.startswith(".") or p in {"__marimo__", "__pycache__", "node_modules"}
                for p in name.split("/")
            )
        ):
            raise ValueError("Invalid draft source")
    merged = before | files
    if sum(len(base64.b64decode(d, validate=True)) for d in merged.values()) > limit:
        raise ValueError("Draft exceeds source limit")
    return draft["request"], files
