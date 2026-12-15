"""Local project catalog and isolated editor instances on one loopback server."""
from __future__ import annotations

import asyncio
import re
import sqlite3
import threading
import unicodedata
import uuid
from contextlib import closing

from starlette.responses import JSONResponse

from .direct_chat import DirectChat
from .physpace import PhySpace
from .templates import create_notebook


class ProjectCloud:
    """Tag only threads created in this editor. Existing org threads stay in the original project."""

    def __init__(self, catalog, project):
        self.catalog, self.project = catalog, project

    def execute(self, action, body):
        with closing(self.catalog.connect()) as db:
            def belongs(key):
                row = db.execute("SELECT project FROM threads WHERE id=?", (key,)).fetchone()
                return (row[0] if row else "") == self.project

            if action not in ("threads", "models", "create") and not belongs(body.get("thread")):
                raise ValueError("Unknown conversation")
            result = self.catalog.cloud.execute(action, body)
            if action == "create":
                db.execute("INSERT INTO threads VALUES (?,?)", (result["id"], self.project))
                db.commit()
            elif action == "threads":
                result = {**result, "items": [r for r in result["items"] if belongs(r["id"])]}
            return result


class Projects:
    def __init__(self, state, cloud):
        self.parent, self.cloud = state, cloud
        self.root = state.workspace / ".sca-editor" / "projects"
        self.instances = {}

    def connect(self):
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.resolve() != self.root:
            raise ValueError("Invalid project directory")
        db = sqlite3.connect(self.root / "catalog.sqlite3")
        db.execute("CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,normalized TEXT UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,project TEXT)")
        return db

    def client(self, key, root):
        if isinstance(self.cloud, DirectChat):
            return self.cloud.for_workspace(root) if key else self.cloud
        if isinstance(self.cloud, PhySpace):
            return ProjectCloud(self, key)
        return None if key else self.cloud

    def create(self, name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or not name.isprintable():
            raise ValueError("INVALID_NAME")
        name = name.strip()
        key = uuid.uuid4().hex
        normalized = unicodedata.normalize("NFKC", name).casefold()
        if normalized in ("local project", "本地项目"):
            raise ValueError("DUPLICATE_NAME")
        with closing(self.connect()) as db, db:
            try:
                db.execute("INSERT INTO projects VALUES (?,?,?)", (key, name, normalized))
            except sqlite3.IntegrityError:
                raise ValueError("DUPLICATE_NAME") from None
            folder = self.root / key
            folder.mkdir()
            create_notebook(folder, "main", "part")
        return {"id": key, "name": name}

    def rows(self):
        if not self.root.exists():
            return []
        with closing(self.connect()) as db:
            return [{"id": key, "name": name} for key, name in db.execute(
                "SELECT id,name FROM projects ORDER BY rowid DESC")]

    async def catalog(self, request):
        try:
            if request.method == "GET":
                return JSONResponse({"items": self.rows()}, headers={"Cache-Control": "no-store"})
            if (request.url.hostname not in ("localhost", "127.0.0.1", "::1")
                    or request.headers.get("origin") != "http://" + request.headers.get("host", "")
                    or request.headers.get("x-sca-project") != "1"):
                return JSONResponse({"error": "LOCAL_ONLY"}, 403)
            body = await request.json()
            return JSONResponse(self.create(body.get("name") if isinstance(body, dict) else None), 201)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, 400)
        except (sqlite3.Error, OSError):
            return JSONResponse({"error": "PROJECT_STORAGE_ERROR"}, 500)

    def load(self, key):
        from .server import WorkspaceState, create_app
        if not re.fullmatch("[0-9a-f]{32}", key):
            return None
        folder = self.root / key
        if not folder.is_dir() or folder.resolve() != folder:
            return None
        with closing(self.connect()) as db:
            if not db.execute("SELECT 1 FROM projects WHERE id=?", (key,)).fetchone():
                return None
        state = WorkspaceState(folder)
        state.port = self.parent.port
        state.prefix = "/p/" + key
        state.hub.attach_loop(asyncio.get_running_loop())
        app = create_app(state, cloud=self.client(key, folder))
        return ProjectSession(state, app)

    async def __call__(self, scope, receive, send):
        key = scope["path_params"]["project"]
        session = self.instances.get(key)
        if session is None:
            session = self.load(key)
            if session:
                self.instances[key] = session
        if not session:
            if scope["type"] == "websocket":
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"error": "PROJECT_NOT_FOUND"}, 404)(scope, receive, send)
        path = "/" + scope["path_params"]["rest"]
        child = dict(scope, path=path, raw_path=path.encode(), path_params={})
        session.active += 1
        if session.timer:
            session.timer.cancel()
        try:
            if scope["type"] == "websocket" and not session.started:
                session.start()
            await session.app(child, receive, send)
        finally:
            session.active -= 1
            if not session.active:
                session.timer = asyncio.get_running_loop().call_later(90, self.retire, key)

    def retire(self, key):
        session = self.instances.pop(key, None)
        if session:
            asyncio.create_task(asyncio.to_thread(session.stop))

    def close(self):
        for session in self.instances.values():
            session.stop()


class ProjectSession:
    def __init__(self, state, app):
        self.state, self.app = state, app
        self.active = 0
        self.timer = None
        self.started = False

    def start(self):
        self.started = True
        state = self.state

        def boot():
            try:
                if state.notebook:
                    state.start_kernel(state.notebook)
            except Exception as exc:
                state.hub.broadcast({"type": "status", "error": f"kernel boot failed: {exc}"})
            state.watch_kernel()

        threading.Thread(target=state._watch_workspace, daemon=True).start()
        threading.Thread(target=boot, daemon=True).start()

    def stop(self):
        self.state._shutdown.set()
        self.state.reserve_switch()
        self.state._drop_kernel()
