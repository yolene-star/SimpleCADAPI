"""Tie one successful publish to its input files, never to a later edit."""

from __future__ import annotations

import importlib.metadata
import sqlite3
import sys
import threading
import time

from ..runtime.params import saved_params_file
from .store import Conflict, Store, safe_path


class History:
    def __init__(self, state):
        self.state = state
        self.lock = threading.RLock()
        self.stores = {}
        self.restoring = False
        self.pending = None
        self.timer = None
        self.drag_until = 0
        self.source = "editor"

    def store(self):
        if not self.state.notebook:
            raise Conflict("No open notebook")
        name = self.state.notebook.relative_to(self.state.workspace).as_posix()
        if name not in self.stores:
            self.stores.setdefault(name, Store(self.state.workspace, name))
        return self.stores[name]

    def notify(self):
        self.state.hub.broadcast({"type": "history.changed"})

    def failed(self, message):
        if self.restoring or not self.state.notebook:
            return
        try:
            self.store().failure(message)
            self.notify()
        except (sqlite3.Error, ValueError, OSError) as exc:
            print(f"[history] failed to record error: {exc}", file=sys.stderr)

    def inputs(self):
        s = self.state
        paths = set(s._dependency_files(s.notebook)[0]) | {s.notebook}
        if s.config:
            saved = saved_params_file(s.config)
            if saved.exists():
                paths.add(saved)
        root = s.workspace
        names = [p.relative_to(root).as_posix() for p in paths]
        return {name: safe_path(root, name).read_bytes() for name in names}

    def published(self, signing, revision):
        if self.restoring or not self.state.notebook or signing is None:
            return
        self.pending = (self.state._generation, revision, signing, self.source)
        self.source = "editor"
        self.schedule()

    def schedule(self):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(0.8, self._auto)
        self.timer.daemon = True
        self.timer.start()

    def drag(self, active):
        self.drag_until = time.monotonic() + 30 if active else 0
        if not active and self.pending:
            self.schedule()

    def _auto(self):
        try:
            with self.lock:
                if self.pending and (
                    self.drag_until > time.monotonic() or self.state._rebuild_inflight
                ):
                    self.schedule()
                    return
                self.flush()
        except (
            sqlite3.Error,
            ValueError,
            OSError,
            SyntaxError,
            importlib.metadata.PackageNotFoundError,
        ) as exc:
            print(f"[history] {exc}", file=sys.stderr)
            self.failed(exc)

    def flush(self):
        s = self.state
        pending = self.pending
        if not pending or self.restoring or not s.notebook:
            return
        generation, revision, signing, source = pending
        if (
            (generation, revision) != (s._generation, s.preview_revision)
            or s.partial is not None
            or s._last_publish_error
        ):
            return
        if s._rebuild_inflight or self.drag_until > time.monotonic():
            raise Conflict("Finish adjusting the model first")
        if not signing.done.wait(10) or not signing.value:
            raise ValueError("No stable source signature")
        model = s.latest_preview_bytes
        if not model or not s._is_whole(model):
            return
        store = self.store()
        files = self.inputs()
        params = s.snapshot()["parameters"]
        if (
            s._signature(s.notebook) != signing.value
            or pending is not self.pending
            or generation != s._generation
        ):
            return
        if any(c.get("errors") or c.get("blocked") for c in s.cells):
            return
        versions = {
            k: importlib.metadata.version(k) for k in ("simplecadapi", "marimo")
        }
        with store.tx() as db:
            old, branch = store.cursor(db)
        key = store.capture(
            files,
            params,
            signing.value,
            model,
            source=source,
            software=versions,
            units={
                k: spec.unit
                for k, spec in s.specs.items()
                if getattr(spec, "unit", None)
            },
            image=s.viewport_png if s._viewport_revision == revision else None,
            guard={"expected": old, "expectedBranch": branch},
        )
        if pending is self.pending:
            self.pending = None
        if key != old:
            self.notify()

    def thumbnail(self, revision, png):
        """A late viewport image must never be assigned to the next version."""
        s = self.state
        with self.lock:
            if (
                revision != s.preview_revision
                or self.restoring
                or s.partial
                or not s.notebook
            ):
                return
            s._viewport_revision = revision
            s.viewport_png = png
            if self.pending or not s.latest_preview_bytes:
                return
            store = self.store()
            with store.tx() as db:
                key, _ = store.cursor(db)
            if key:
                info = store.get(key)
                if (
                    not info["image"]
                    and store.read(info["preview"]) == s.latest_preview_bytes
                ):
                    store.update(key, image=store.put(png), thumbnail=True)
                    self.notify()
