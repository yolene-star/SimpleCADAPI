"""Bounded, per-turn reuse. The tool trace and final rebuild remain authoritative."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess

from . import model_worker


def _enabled():
    return os.environ.get("SCA_AGENT_EFFICIENCY") != "0"


def compact_messages(messages):
    """Shorten redundant successful reads only in the outgoing provider copy."""
    outgoing = messages.copy()
    if not _enabled():
        return outgoing
    latest = {}
    pending = {}
    version = 0
    for i, message in enumerate(messages):
        if message["role"] == "assistant":
            # IDs are local to each assistant batch. Historical plain text rows
            # contain no calls and must not inherit another batch's labels.
            pending = {
                call["id"]: call["function"] for call in message.get("tool_calls", [])
            }
        if message["role"] != "tool":
            continue
        call = pending.pop(message["tool_call_id"], None)
        if not call:
            continue
        name = call["name"]
        if name in {"write_file", "edit_file"}:
            version += 1
        content = message["content"]
        if (
            name not in {"api_reference", "read_file", "list_files"}
            or len(content) < 128
        ):
            continue
        try:
            result = json.loads(content)
        except ValueError:
            continue
        if isinstance(result, dict) and (
            result.get("ok") is False or "error" in result
        ):
            continue
        scope = None if name == "api_reference" else version
        signature = (scope, name, call["arguments"], content)
        older = latest.get(signature)
        if older is not None:
            outgoing[older] = {
                **messages[older],
                "content": json.dumps(
                    {"duplicate": f"See later identical {name} result."}
                ),
            }
        latest[signature] = i
    return outgoing


def _image_id():
    """A mutable Docker tag alone cannot identify the worker that ran a check."""
    try:
        info = subprocess.run(
            ["docker", "image", "inspect", "--format={{.Id}}", model_worker.IMAGE],
            capture_output=True,
            check=False,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    identifier = info.stdout.strip()
    if not info.returncode and re.fullmatch(rb"sha256:[0-9a-f]{64}", identifier):
        return identifier
    return None


def _worker():
    image = _image_id()
    if image:
        endpoint = tuple(
            os.environ.get(k)
            for k in (
                "DOCKER_CONTEXT",
                "DOCKER_HOST",
                "DOCKER_CONFIG",
                "DOCKER_CERT_PATH",
                "DOCKER_TLS_VERIFY",
            )
        )
        return image, endpoint, tuple(model_worker.command("component"))
    return None


class ComponentCache:
    """One small successful Docker component report per LocalTools instance."""

    def __init__(self):
        self._last = None

    def lookup(self, root, path, revision, mode, component, targets, requested):
        prior, self._last = self._last, None
        if not _enabled() or mode != "docker" or not component:
            return None, None
        worker = _worker()
        if not worker:
            return None, None
        key = (
            root,
            path,
            revision,
            hashlib.sha256(
                json.dumps([targets, requested], sort_keys=True).encode()
            ).digest(),
            worker,
        )
        if prior and prior[0] == key:
            self._last = prior
            return key, {"cache_hit": True, **json.loads(prior[1])}
        return key, None

    def store(self, key, result):
        if key is None or not (result.get("ok") and result.get("component_only")):
            return result
        encoded = json.dumps(result, ensure_ascii=False).encode()
        if len(encoded) <= 256 * 1024 and key[-1] == _worker():
            self._last = key, encoded
        return {"cache_hit": False, **result}
