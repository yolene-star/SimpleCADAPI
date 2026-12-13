"""Preflight before taking the notebook offline. Recover interrupted writes on editor startup."""

from __future__ import annotations

import json
from pathlib import Path

from .store import Conflict, Store, atomic_write, digest, safe_path
from .validation import check, same_geometry


def journal_path(root):
    return root / ".sca-editor" / "history" / "restore.json"


def recover(root: Path):
    journal = journal_path(root)
    if not journal.is_file():
        return
    data = json.loads(journal.read_text(encoding="utf8"))
    store = Store(root, data["book"])
    with store.tx() as db:
        cursor = store.cursor(db)
    if cursor != tuple(data["to"]) or data["to"] == data["from"]:
        for name, before in data["before"].items():
            target = safe_path(root, name)
            current = digest(target.read_bytes()) if target.exists() else None
            if current == before:
                continue
            if current != data["after"][name]:
                raise Conflict(
                    f"Interrupted restore; external change in {name}. Preserve both copies before recovery."
                )
            if before is None:
                target.unlink(missing_ok=True)
            else:
                atomic_write(target, store.read(before))
    journal.unlink()


def restore(history, store, key, branch, body, *, create=False):
    state = history.state
    info = store.get(key)
    if info["kind"] == "backup":
        raise ValueError("Download this draft to recover its files")
    with store.tx() as db:
        old, old_branch = store.cursor(db)
    if create and any(r["name"] == branch for r in store.list()["branches"]):
        raise Conflict("Branch name is taken")
    target = store.files(key)
    target_preview = store.read(info["preview"])
    previous = store.get(old)["files"] if old else {}
    try:
        working = history.inputs()
    except (ValueError, OSError, SyntaxError):
        working = {}
    # Include the old dependency set even if the open notebook is temporarily unparsable.
    for name in {store.book, *previous, *target}:
        p = safe_path(store.root, name)
        if p.is_file():
            working[name] = p.read_bytes()
    writes = {name: blob for name, blob in target.items() if working.get(name) != blob}
    # A saved override that did not exist at the destination must disappear.
    for name in working:
        if (
            name.endswith("/params.json")
            and "__marimo__/simplecad-native/" in name
            and name not in target
        ):
            writes[name] = None
    affected = sorted(k for k in writes if k != store.book and "__marimo__/" not in k)
    if affected and not body.get("confirm"):
        return {"confirmFiles": affected}
    if (
        old == key
        and not writes
        and not state.partial
        and not state._last_publish_error
        and (create or old_branch != branch)
    ):
        store.checkout(key, branch, create=create, guard=body)
        return {"id": key}
    if store.book not in working:
        raise Conflict("Open notebook is missing")
    generation_before_check = state._generation
    # Execute from frozen inputs, even for a previously validated version.
    check(store, key, force=True)
    store.guard(body)
    if (
        history.store() is not store
        or state._superseded(generation_before_check)
        or state._rebuild_inflight
        or state._module_busy
        or state._selection_busy
    ):
        raise Conflict("Editor changed during verification")
    for name in set(working) | set(target):
        p = safe_path(store.root, name)
        if (p.read_bytes() if p.exists() else None) != working.get(name):
            raise Conflict("Files changed during verification. Try again.")
    if not old or working != store.files(old):
        store.capture(working, {}, "", None, kind="backup", source="restore")
    journal = journal_path(store.root)
    if journal.exists():
        raise Conflict("Previous restore is incomplete")
    before = {
        name: store.put(working[name]) if name in working else None for name in writes
    }
    after = {
        name: digest(value) if value is not None else None
        for name, value in writes.items()
    }
    record = {
        "book": store.book,
        "before": before,
        "after": after,
        "from": [old, old_branch],
        "to": [key, branch],
    }
    atomic_write(journal, json.dumps(record).encode())
    history.restoring = True
    history.pending = None
    try:
        generation = state.reserve_switch()
        state.announce_opening(state.notebook)
        state._drop_kernel()
        state.module_path = None
        state.emit_module("close")
        state.features.reset_history()
        for name, data in writes.items():
            path = safe_path(store.root, name)
            if data is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, data)
        state.open_notebook(store.book, generation=generation)
        if (
            state._superseded(generation)
            or state.partial is not None
            or state._last_publish_error
            or not state.latest_preview_bytes
        ):
            raise ValueError(
                state._last_publish_error or "Rebuilt version is incomplete"
            )
        if (
            not same_geometry(state.latest_preview_bytes, target_preview)
            or history.inputs() != target
        ):
            raise Conflict("Reopened notebook differs from the selected version")
        store.checkout(key, branch, create=create, guard=body)
    except Exception:
        state._drop_kernel()
        recover(store.root)
        state.open_notebook(store.book)
        raise
    finally:
        history.restoring = False
    journal.unlink()
    return {"id": key}
