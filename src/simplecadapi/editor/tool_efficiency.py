"""Bounded, per-turn reuse. The tool trace and final rebuild remain authoritative."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections import OrderedDict

from . import api_help, model_worker


def _enabled():
    return os.environ.get("SCA_AGENT_EFFICIENCY") != "0"


class ReferenceCache:
    """Reuse SDK introspection within one turn, never cache a tool failure."""

    def __init__(self):
        self._docs = OrderedDict()

    def _lookup(self, name, full):
        key = api_help.canonical_name(name)
        if not key:
            raise ValueError("Specify an SDK name, partial name or notebook")
        if not _enabled():
            return api_help.reference(key)
        if key not in self._docs:
            value = api_help.reference(key)
            if len(self._docs) >= 64:
                self._docs.popitem(last=False)
            self._docs[key] = value
        self._docs.move_to_end(key)
        value = self._docs[key]
        if isinstance(value, list):
            value = value.copy()
        return value if full else api_help.brief(key, value)

    def query(self, arguments):
        full = arguments.get("full", False)
        names = arguments.get("names", [arguments.get("name")])
        if (
            not isinstance(full, bool)
            or ("name" in arguments and "names" in arguments)
            or not isinstance(names, list)
            or not 1 <= len(names) <= 8
            or not all(isinstance(n, str) and n.strip() for n in names)
        ):
            raise ValueError("Supply name or 1-8 non-empty names")
        if "names" not in arguments:
            return self._lookup(names[0], full)
        return {n: self._lookup(n, full) for n in dict.fromkeys(names)}


def _compact_reference(outgoing, latest, index, arguments, result):
    """Use individual names so overlapping batches and single calls can share docs."""
    try:
        request = json.loads(arguments)
    except (TypeError, ValueError):
        return
    if not isinstance(request, dict):
        return
    if isinstance(result, dict):
        names = request.get("names")
        if (
            not isinstance(names, list)
            or not all(isinstance(n, str) for n in names)
            or set(names) != set(result)
        ):
            return
        items = result.items()
    else:
        items = [(request.get("name"), result)]
    for key, value in items:
        if not isinstance(key, str) or not isinstance(value, (str, list)):
            continue
        body = json.dumps(value, ensure_ascii=False)
        if len(body) < 128:
            continue
        signature = api_help.canonical_name(key), body
        previous = latest.get(signature)
        if previous is not None:
            earlier, batch_key = previous
            original = outgoing[earlier]
            if batch_key is None:
                replacement = {"duplicate": "See later identical api_reference result."}
            else:
                replacement = json.loads(original["content"])
                replacement[batch_key] = "See later identical api_reference result."
            outgoing[earlier] = {
                **original,
                "content": json.dumps(replacement, ensure_ascii=False),
            }
        latest[signature] = (index, key if isinstance(result, dict) else None)


def compact_messages(messages, *, skill=None):
    """Shorten successful reads only in the outgoing provider copy."""
    outgoing = messages.copy()
    if not _enabled():
        return outgoing
    latest = {}
    references = {}
    pending = {}
    skill_reads = []
    turn = 0
    version = 0
    for i, message in enumerate(messages):
        if message["role"] == "assistant":
            if message.get("tool_calls"):
                turn += 1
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
        if name == "read_skill" and skill is not None:
            skill_reads.append((i, turn))
            continue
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
        if name == "api_reference":
            _compact_reference(outgoing, references, i, call["arguments"], result)
            continue
        signature = (version, name, call["arguments"], content)
        older = latest.get(signature)
        if older is not None:
            outgoing[older] = {
                **messages[older],
                "content": json.dumps(
                    {"duplicate": f"See later identical {name} result."}
                ),
            }
        latest[signature] = i
    if skill is not None:
        skill.compact(outgoing, skill_reads, turn)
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
