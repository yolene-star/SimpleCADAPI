from starlette.testclient import TestClient

from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.server import WorkspaceState, create_app
from simplecadapi.editor.templates import create_notebook

ORIGIN = "http://127.0.0.1"
HEADERS = {"origin": ORIGIN, "x-sca-project": "1", "x-sca-chat": "1"}


def test_projects(tmp_path):
    create_notebook(tmp_path, "existing")
    root = WorkspaceState(tmp_path)
    root.port = 7000
    chat = DirectChat(tmp_path, "https://example.invalid", "local", "fixture")
    app = create_app(root, cloud=chat)
    with TestClient(app, base_url=ORIGIN) as c:
        assert c.post("/api/projects", json={"name": "X"}).status_code == 403
        c.headers.update(HEADERS)
        for name in ("", "  ", "a" * 65, "local project", None):
            assert c.post("/api/projects", json={"name": name}).status_code == 400
        keys = [c.post("/api/projects", json={"name": name}).json()["id"]
                for name in ("测试项目", "Desk")]
        assert c.post("/api/projects", json={"name": " desk "}).status_code == 400
        assert len(c.get("/api/projects").json()["items"]) == 2
        a, b = ["/p/" + key for key in keys]
        assert c.get("/p/invalid/api/workspace").status_code == 404
        assert [r["path"] for r in c.get("/api/workspace").json()["notebooks"]] == ["existing.py"]
        assert c.post("/api/workspace/open", json={
            "path": f".sca-editor/projects/{keys[0]}/main.py"}).status_code == 400
        for prefix in (a, b):
            assert [r["path"] for r in c.get(prefix + "/api/workspace").json()["notebooks"]] == ["main.py"]
            assert c.get(prefix + "/api/history").json()["versions"] == []
        first, second = [app.state.projects.instances[k].state for k in keys]
        assert first.hub is not second.hub
        assert first.preview_url == ORIGIN + ":7000" + a + "/api/runtime/preview"
        assert first.workspace != second.workspace
        version = first.history.store().capture({"main.py": b"only A"}, {}, "a", b"preview A")
        assert c.get(a + "/api/history").json()["current"] == version
        assert c.get(b + "/api/history").json()["versions"] == []
        assert c.get(a + f"/api/history/{version}/preview").content == b"preview A"
        assert c.get(b + f"/api/history/{version}/preview").status_code >= 400
        thread = c.post(a + "/api/physpace/create", json={"title": "Sample"}).json()
        for prefix in ("", b):
            assert c.post(prefix + "/api/physpace/threads", json={}).json()["items"] == []
            assert c.post(prefix + "/api/physpace/messages", json={"thread": thread["id"]}).status_code == 400

    with TestClient(create_app(WorkspaceState(tmp_path), cloud=chat), base_url=ORIGIN) as c:
        c.headers.update(HEADERS)
        assert c.get(a + "/api/history").json()["current"] == version
        assert c.get("/api/projects").json()["items"][0]["name"] == "Desk"
        assert c.post(a + "/api/physpace/threads", json={}).json()["items"] == [thread]
