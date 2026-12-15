"""Content-addressed inputs and immutable version ancestry. One SQLite transaction per mutation."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


class Conflict(ValueError):
    """The working copy has moved since this request was prepared."""


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_path(root: Path, name: str) -> Path:
    rel = PurePosixPath(name)
    if (
        not rel.parts
        or rel.is_absolute()
        or ".." in rel.parts
        or ":" in name
        or "\\" in name
        or name != rel.as_posix()
    ):
        raise ValueError(f"Invalid project path: {name}")
    if rel.parts[0].lower() in {".git", ".sca-editor", ".venv"}:
        raise ValueError(f"Reserved project path: {name}")
    p = root / name
    if p.resolve() != p or not p.resolve().is_relative_to(root):
        raise ValueError(f"External or linked input: {name}")
    return p


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def without_selection(data: bytes) -> bytes:
    """The editor writes a generated selection cell even for a single viewport click."""
    try:
        source = data.decode("utf-8-sig")
        lines = source.splitlines(keepends=True)
        for node in reversed(ast.parse(source).body):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.decorator_list
                and lines[node.lineno].strip() == "# ---- selection ----"
            ):
                del lines[node.decorator_list[0].lineno - 1 : node.end_lineno]
        return "".join(lines).rstrip().encode()
    except (UnicodeError, SyntaxError):
        return data


def label(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("A name of 1–120 characters is required")
    return name.strip()


class Store:
    def __init__(self, workspace: Path, notebook: str):
        self.root = workspace.resolve()
        self.book = notebook
        safe_path(self.root, notebook)
        self.directory = self.root / ".sca-editor" / "history"
        if self.directory.resolve() != self.directory:
            raise ValueError("Linked history directory")
        self.objects = self.directory / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.db = self.directory / "history.sqlite3"
        with self.tx() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS cursors(book TEXT PRIMARY KEY, tip TEXT, branch TEXT);
            CREATE TABLE IF NOT EXISTS branches(book TEXT, name TEXT, head TEXT, PRIMARY KEY(book,name));
            CREATE TABLE IF NOT EXISTS versions(book TEXT, id TEXT PRIMARY KEY, info TEXT);
            CREATE INDEX IF NOT EXISTS by_book ON versions(book);
            CREATE TABLE IF NOT EXISTS failures(book TEXT, created TEXT, error TEXT);
            """)
            db.execute(
                "INSERT OR IGNORE INTO cursors VALUES (?,NULL,'main')", (self.book,)
            )

    @contextmanager
    def tx(self, write=False):
        db = sqlite3.connect(self.db, timeout=10)
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def put(self, data):
        key = digest(data)
        path = self.objects / key
        if not path.exists():
            atomic_write(path, data)
        elif digest(path.read_bytes()) != key:
            raise ValueError(f"Damaged history object {key}")
        return key

    def read(self, key):
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("Invalid history object")
        data = (self.objects / key).read_bytes()
        if digest(data) != key:
            raise ValueError(f"Corrupted history object {key}")
        return data

    def cursor(self, db):
        return db.execute(
            "SELECT tip, branch FROM cursors WHERE book=?", (self.book,)
        ).fetchone()

    def guard(self, body, db=None):
        if db is None:
            with self.tx() as conn:
                return self.guard(body, conn)
        tip, branch = self.cursor(db)
        if (
            body.get("expected", tip),
            body.get("expectedBranch", branch),
            body.get("notebook", self.book),
        ) != (tip, branch, self.book):
            raise Conflict("History changed. Refresh before continuing.")

    def get(self, key, db=None):
        if db is None:
            with self.tx() as conn:
                return self.get(key, conn)
        row = db.execute(
            "SELECT info FROM versions WHERE book=? AND id=?", (self.book, key)
        ).fetchone()
        if not row:
            raise ValueError("Unknown version")
        return json.loads(row[0])

    @staticmethod
    def public(info):
        return {
            k: v
            for k, v in info.items()
            if k
            not in ("files", "signature", "identity", "preview", "image", "artifacts")
        }

    def files(self, key):
        return {name: self.read(blob) for name, blob in self.get(key)["files"].items()}

    def list(self):
        with self.tx() as db:
            db.execute("BEGIN")
            tip, branch = self.cursor(db)

            def rows(query):
                return db.execute(query, (self.book,))

            records = [
                json.loads(serialized)
                for (serialized,) in rows(
                    "SELECT info FROM versions WHERE book=? ORDER BY rowid DESC"
                )
            ]
            by_id = {info["id"]: info for info in records}
            versions = []
            for info in records:
                version = self.public(info)
                parent = by_id.get(info["parent"])
                if parent is not None and "files" in info and "files" in parent:
                    before, after = parent["files"], info["files"]
                    version["changedFiles"] = sorted(
                        path for path in before.keys() | after.keys()
                        if before.get(path) != after.get(path)
                    )
                versions.append(version)

            return {
                "notebook": self.book,
                "current": tip,
                "branch": branch,
                "versions": versions,
                "branches": [
                    {"name": k, "head": v}
                    for k, v in rows("SELECT name,head FROM branches WHERE book=?")
                ],
                "events": [
                    {"created": t, "error": e}
                    for t, e in rows(
                        "SELECT created,error FROM failures WHERE book=? ORDER BY rowid DESC LIMIT 20"
                    )
                ],
            }

    def failure(self, error):
        with self.tx(True) as db:
            db.execute(
                "INSERT INTO failures VALUES (?,?,?)",
                (self.book, timestamp(), str(error)[-500:]),
            )

    def head(self, branch, db=None):
        if db is None:
            with self.tx() as conn:
                return self.head(branch, conn)
        row = db.execute(
            "SELECT head FROM branches WHERE book=? AND name=?", (self.book, branch)
        ).fetchone()
        if not row:
            raise ValueError("Unknown branch")
        return row[0]

    def update(self, key, *, guard=None, **changes):
        with self.tx(True) as db:
            self.guard(guard or {}, db)
            info = self.get(key, db)
            info.update(changes)
            db.execute("UPDATE versions SET info=? WHERE id=?", (json.dumps(info), key))
            return self.public(info)

    def fingerprint(self, files):
        hashes = {
            k: digest(without_selection(v) if k == self.book else v)
            for k, v in files.items()
        }
        return digest(json.dumps(hashes, sort_keys=True).encode())

    def capture(
        self,
        files,
        params,
        signature,
        model,
        *,
        kind="auto",
        source="editor",
        image=None,
        software=None,
        units=None,
        guard=None,
    ):
        for path in files:
            safe_path(self.root, path)
        if self.book not in files or (kind != "backup" and not model):
            raise ValueError("Incomplete version")
        identity = self.fingerprint(files)
        with self.tx(True) as db:
            self.guard(guard or {}, db)
            tip, branch = self.cursor(db)
            advance = kind != "backup"
            if advance and tip:
                if self.get(tip, db)["identity"] == identity:
                    return tip
                if self.head(branch, db) != tip:
                    branch = "fork-" + uuid.uuid4().hex[:8]
            key = uuid.uuid4().hex
            info = {
                "id": key,
                "parent": tip,
                "branch": branch,
                "created": timestamp(),
                "kind": kind,
                "name": "",
                "summary": "",
                "source": source,
                "check": None,
                "params": params,
                "signature": signature,
                "identity": identity,
                "software": software or {},
                "units": units or {},
                "files": {name: self.put(data) for name, data in files.items()},
                "preview": self.put(model) if advance else None,
                "thumbnail": bool(image),
                "image": self.put(image) if image else None,
            }
            db.execute(
                "INSERT INTO versions VALUES (?,?,?)",
                (self.book, key, json.dumps(info)),
            )
            if advance:
                db.execute(
                    "INSERT OR REPLACE INTO branches VALUES (?,?,?)",
                    (self.book, branch, key),
                )
                db.execute(
                    "UPDATE cursors SET tip=?,branch=? WHERE book=?",
                    (key, branch, self.book),
                )
            return key

    def checkout(self, key, branch, *, create=False, guard=None):
        branch = label(branch)
        with self.tx(True) as db:
            self.guard(guard or {}, db)
            if self.get(key, db)["kind"] == "backup":
                raise ValueError("Download this draft to recover its files")
            if create:
                if not db.execute(
                    "INSERT OR IGNORE INTO branches VALUES (?,?,?)",
                    (self.book, branch, key),
                ).rowcount:
                    raise Conflict("Branch name is taken")
            else:
                self.head(branch, db)
            db.execute(
                "UPDATE cursors SET tip=?,branch=? WHERE book=?",
                (key, branch, self.book),
            )

    def create(self, name, key):
        self.checkout(key, name, create=True)

    def rename(self, old, new):
        new = label(new)
        with self.tx(True) as db:
            self.head(old, db)
            if not db.execute(
                "UPDATE OR IGNORE branches SET name=? WHERE book=? AND name=?",
                (new, self.book, old),
            ).rowcount:
                raise Conflict("Branch name is taken")
            db.execute(
                "UPDATE cursors SET branch=? WHERE book=? AND branch=?",
                (new, self.book, old),
            )
            for key, raw in db.execute(
                "SELECT id,info FROM versions WHERE book=?", (self.book,)
            ).fetchall():
                info = json.loads(raw)
                if info["branch"] == old:
                    info["branch"] = new
                    db.execute(
                        "UPDATE versions SET info=? WHERE id=?", (json.dumps(info), key)
                    )
