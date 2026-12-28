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
RESUME = re.compile(r"恢复已验证版本(?:[，,：:\s]+(.*))?[。！!]?", re.DOTALL)
DISMISS = re.compile(r"丢弃已验证版本[。！!]?")
NEW_TASK = re.compile(
    r"新建|另做|重新开始|从头|从空|另建|\b(?:new project|start over)\b", re.IGNORECASE
)


def followup(text):
    """Only action requests may implicitly resume a failed build."""
    if NEW_TASK.search(text) or re.search(
        r"不要继续|不(?:用|要|必)(?:再)?(?:改|修|恢复)|"
        r"如何|为什么|怎么|能否|解释|仅查看|只看|[?？]|\bexplain\b",
        text,
        re.IGNORECASE,
    ):
        return False
    return bool(
        re.search(
            r"继续|接着|再试|修复|修正|改[为成到至]|修改|调[整到至]|平移|移动|进给|加宽|加厚|"
            r"增大|缩小|增加|新增|添加|去掉|删除|重新运行|"
            r"\b(?:continue|resume|retry|fix|adjust|change|modify|move|translate|resize)\b",
            text,
            re.IGNORECASE,
        )
    )


def retry(text):
    """Reuse original targets for a retry, not for a new requested dimension."""
    return bool(
        re.fullmatch(
            r"(?:请|请你|帮我)?(?:继续|接着|再试|修复|重新运行|continue|resume|retry)"
            r"(?:修复|修正|运行|建模|完成|重试|上次的?模型|之前的?模型|一下)?[。！!]*",
            text.strip(),
            re.IGNORECASE,
        )
    )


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


def interrupted_turn(rows):
    """Only the directly preceding failed assistant turn can authorize a retry."""
    if len(rows) < 2 or rows[-2]["role"] != "user" or rows[-1]["role"] != "assistant":
        return None
    for part in rows[-1]["parts"]:
        content = part["content"]
        if part["type"] == "tool" and content.get("name") == "model_acceptance":
            report = json.loads(content["text"])
            if report.get("status") == "failed":
                return report.get("continuation")
    return None


def continuation(path, before, request, drawing, kind):
    """Bind the retry to this thread's base and the exact saved artifact, if any."""
    state = {"kind": kind, "request": request, "base": baseline(path, before)}
    if drawing:
        state["drawing"] = drawing
    if kind != "request":
        state["manifest"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return state


def resolve_interruption(rows, recovery, before, pending, draft, limit):
    """Resolve only a matching saved request and unchanged isolated snapshot."""
    kind = recovery["kind"]
    if kind not in {"draft", "checkpoint", "request"}:
        raise ValueError("Invalid continuation source")
    path = pending if kind == "checkpoint" else draft
    if kind != "request" and path.stat().st_size > 2 * limit:
        raise ValueError("Invalid resume manifest size")
    original = original_request(rows, recovery["request"])
    expected = continuation(
        path, before, recovery["request"], recovery.get("drawing"), kind
    )
    if not original or recovery != expected:
        raise ValueError("Changed interrupted turn")
    # Reuse measured dimensions in this turn, never raw image data.
    for part in rows[-1]["parts"]:
        if part["type"] == "tool" and part["content"].get("name") == "image_plate":
            image = json.loads(part["content"]["text"])
            if not image.pop("ready", False) or "plate" not in image:
                raise ValueError("Missing original image measurements")
            return original, image
    return original, None


def failed_drawing_id(rows, *, before=None):
    """Only the adjacent failed build can supply a drawing without a draft.

    Old checkpoints may identify the edit but predate the drawing field.
    Never scan past an intervening conversation, dismissal or unrelated task.
    """
    from .assembly_requirements import assembly_request

    if before is not None:
        index = next(
            (
                i
                for i in reversed(range(len(rows)))
                if rows[i]["role"] == "user"
                and prompt_id(rows[i]["parts"][0]["content"]["text"]) == before
            ),
            0,
        )
        rows = rows[:index]
    if len(rows) < 2 or rows[-2]["role"] != "user" or rows[-1]["role"] != "assistant":
        return None
    text = rows[-2]["parts"][0]["content"]["text"]
    if not assembly_request(text):
        return None
    for part in rows[-1]["parts"]:
        content = part["content"]
        if part["type"] == "tool" and content.get("name") == "model_acceptance":
            event = json.loads(content["text"])
            if event.get("status") == "failed" and not event.get("resumed_from"):
                return prompt_id(text)
    return None


def baseline(path, files):
    # Bind even a first-turn draft to its own thread and original workspace.
    digest = hashlib.sha256(path.parent.name.encode())
    for name, data in sorted(files.items()):
        digest.update(name.encode() + b"\0")
        digest.update(data.encode() + b"\0")
    return digest.hexdigest()


def save(path, before, after, request_id, *, probe_task=None, drawing_id=None):
    files = {name: data for name, data in after.items() if before.get(name) != data}
    if files:
        draft = {"base": baseline(path, before), "request": request_id, "files": files}
        if drawing_id and drawing_id != request_id:
            draft["drawing"] = drawing_id
        if probe_task and "probe.py" in files and "probe.py" not in before:
            draft["probe_task"] = probe_task
        atomic_write(path, json.dumps(draft).encode())
    return len(files)


def load(path: Path, before, stage, limit):
    """Validate on read. A draft cannot supply its own base, paths or acceptance."""
    if not path.is_file() or path.stat().st_size > 2 * limit:
        raise ValueError("Invalid draft size")
    draft = json.loads(path.read_bytes())
    if not isinstance(draft, dict) or draft.get("base") != baseline(path, before):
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
    return (
        draft["request"],
        files,
        draft.get("probe_task"),
        draft.get("drawing", draft["request"]),
    )
