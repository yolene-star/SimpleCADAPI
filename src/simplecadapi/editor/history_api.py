"""HTTP surface shared by the editor, local Agent CLI and comparison viewer."""

import asyncio
import json
import sqlite3
from urllib.parse import quote

from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from ..versioning.restore import restore
from ..versioning.store import Conflict, label
from ..versioning.validation import check, compare, same_geometry, sources


def _export(history, store, body, current):
    """Download the displayed revision, without naming it or moving the cursor."""
    formats = {
        "step": ("step", "model/step"),
        "scadpkg": ("scadpkg", "application/octet-stream"),
        "sources": ("zip", "application/zip"),
    }
    kind = body.get("format")
    if not isinstance(kind, str) or kind not in formats:
        raise ValueError("Unknown model format")
    state = history.state
    revision = body.get("revision")
    if not current or type(revision) is not int or body.get("notebook") != store.book:
        raise Conflict("No matching model preview")
    info = store.get(current)

    def ensure_current():
        if (
            history.store() is not store
            or state.preview_revision != revision
            or state.partial is not None
            or state._last_publish_error
            or state._rebuild_inflight
            or history.restoring
            or history.pending
            or any(c.get("errors") or c.get("blocked") for c in state.cells)
            or store.fingerprint(history.inputs()) != info["identity"]
        ):
            raise Conflict("Run current changes successfully before exporting")
        store.guard({"expected": current})

    ensure_current()
    preview = state.latest_preview_bytes
    if not preview:
        raise Conflict("No model preview")
    recorded = store.read(info["preview"])
    if preview != recorded and not same_geometry(preview, recorded):
        raise Conflict("The model preview has changed")
    if kind == "sources":
        data = sources(store, current)
    else:
        report = check(store, current)
        if not report.get("valid") or not report.get("step_valid"):
            raise ValueError("Model validation failed")
        data = store.read(store.get(current)["artifacts"][kind])
    # A rebuild may take time. Do not send an old model after an edit or switch.
    ensure_current()
    ext, mime = formats[kind]
    filename = quote(state.notebook.stem + "." + ext, safe="")
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "no-store",
        },
    )


def _get(store, path):
    if path == "history":
        return store.list()
    if path == "branches":
        return {"branches": store.list()["branches"]}
    _, key, *items = path.split("/")
    info = store.get(key)
    if not items:
        # A restored Agent gets only its ancestors, never a sibling's later requests.
        ancestors = []
        parent = info["parent"]
        with store.tx() as db:
            while parent:
                node = store.get(parent, db)
                if node["name"] or node["summary"] or node.get("request"):
                    ancestors.append(
                        {
                            k: node[k]
                            for k in ("id", "name", "request", "summary")
                            if k in node
                        }
                    )
                parent = node["parent"]
        return dict(
            store.public(info), files=sorted(info["files"]), context=ancestors[::-1]
        )
    if items == ["sources"]:
        return Response(
            sources(store, key),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{key}.zip"'},
        )
    if items == ["step"]:
        return Response(
            store.read(info["artifacts"]["step"]),
            media_type="model/step",
            headers={"Content-Disposition": f'attachment; filename="{key}.step"'},
        )
    if items == ["thumbnail"] and info.get("image"):
        return Response(store.read(info["image"]), media_type="image/png")
    if items == ["preview"] and info.get("preview"):
        return Response(
            store.read(info["preview"]), media_type="application/vnd.simplecad.preview"
        )
    if (
        len(items) == 3
        and items[0] == "compare"
        and items[2] in ("added", "removed", "common")
    ):
        right = store.get(items[1])["id"]
        target = (
            store.directory / "comparisons" / key / right / (items[2] + ".scapreview")
        )
        return Response(
            target.read_bytes(), media_type="application/vnd.simplecad.preview"
        )
    raise ValueError("Unavailable version artifact")


def command(history, path, body, method):
    state = history.state
    if not state.notebook:
        if path == "history" and method == "GET":
            return {
                "current": None,
                "branch": "main",
                "versions": [],
                "branches": [],
                "events": [],
                "notebook": "",
            }
        raise Conflict("No open notebook")
    store = history.store()
    if method == "GET":
        return _get(store, path)
    with history.lock:
        if path == "inspection/explode":
            with store.tx() as db:
                current, _ = store.cursor(db)
            key = body.get("id")
            if key == "current":
                key = current
            report = (store.get(key).get("check") if key else {}) or {}
            return {
                "explode": report.get("explode", {}),
                "ground": report.get("ground", []),
            }
        history.flush()
        store.guard(body)
        with store.tx() as db:
            current, _ = store.cursor(db)
        if path == "history/export":
            return _export(history, store, body, current)
        if history.store() is not store:
            raise Conflict("Editor changed")
        key = body.get("id") or current
        if path == "history/compare":
            return compare(store, body["left"], body["right"])
        if not key:
            raise Conflict("Wait for a successful model run")
        if path == "history/save":
            name = label(body["name"])
            if (
                state._last_publish_error
                or state.partial is not None
                or state._rebuild_inflight
                or store.get(current)["identity"] != store.fingerprint(history.inputs())
            ):
                raise Conflict("Run current changes successfully before saving")
            return {
                "id": current,
                "check": check(store, current, name=name, guard=body),
            }
        if path == "inspection/check":
            return {"id": key, "check": check(store, key, force=True)}
        if path == "history/annotate":
            fields = {
                k: str(body[k])[:2000]
                for k in ("summary", "session", "message", "request", "source")
                if k in body
            }
            return {"version": store.update(key, guard=body, **fields)}
        if path == "branches" and method == "PATCH":
            store.rename(body["name"], body["newName"])
            return {}
        if path == "branches/switch":
            key = store.head(body["name"])
        branch = (
            store.get(key)["branch"]
            if path == "history/restore"
            else label(body["name"])
        )
        if path == "branches" and key == current:
            store.create(branch, key)
            return {"id": key}
        return restore(history, store, key, branch, body, create=path == "branches")


def routes(state):
    async def handle(request):
        path = request.url.path.removeprefix("/api/")
        try:
            method = "GET" if request.method == "HEAD" else request.method
            if (
                method != "GET"
                and request.headers.get("content-type", "").split(";")[0]
                != "application/json"
            ):
                return JSONResponse(
                    {"ok": False, "error": "Expected application/json"}, status_code=415
                )
            body = {} if method == "GET" else json.loads(await request.body() or b"{}")
            if not isinstance(body, dict):
                raise TypeError("Expected a JSON object")
            result = await asyncio.to_thread(command, state.history, path, body, method)
            if isinstance(result, Response):
                return result
            if method != "GET" and path != "inspection/explode":
                state.history.notify()
            return JSONResponse(dict(ok=True, **result))
        except (
            ValueError,
            OSError,
            KeyError,
            RuntimeError,
            sqlite3.Error,
            TypeError,
            SyntaxError,
        ) as exc:
            if (
                isinstance(exc, (ValueError, OSError))
                and not isinstance(exc, Conflict)
                and request.method != "GET"
            ):
                state.history.failed(exc)
            return JSONResponse(
                {"ok": False, "error": str(exc)[:800]},
                status_code=409 if isinstance(exc, Conflict) else 400,
            )

    return [
        Route("/api/branches", handle, methods=["GET", "POST", "PATCH"]),
        Route("/api/history", handle),
        Route("/api/history/{path:path}", handle, methods=["GET"]),
        *[
            Route("/api/" + path, handle, methods=["POST"])
            for path in (
                "history/export",
                "history/save",
                "history/restore",
                "history/annotate",
                "history/compare",
                "inspection/check",
                "inspection/explode",
                "branches/switch",
            )
        ],
    ]
