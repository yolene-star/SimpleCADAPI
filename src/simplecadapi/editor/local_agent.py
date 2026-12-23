"""File and notebook tools for explicitly enabled local CAD conversations."""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import subprocess
import sys

from .physpace import CloudError


def _tool(name, description, properties, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}}}


TOOLS = [
    _tool("list_files", "List editable Python and Markdown files in this CAD project.", {}),
    _tool("read_file", "Read one project source file.", {"path": {"type": "string"}}, ["path"]),
    _tool("edit_file", "Replace one unique literal substring in a previously read file. Read the updated file after external changes.",
          {k: {"type": "string"} for k in ("path", "old", "new")}, ["path", "old", "new"]),
    _tool("write_file", "Write a complete UTF-8 Python or Markdown project file. Read existing files before changing them.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("api_reference", "Inspect a SimpleCADAPI operation signature and documentation, or list matching operation names.",
          {"name": {"type": "string"}}, ["name"]),
    _tool("run_model", "Execute a project notebook, validate its product and motion targets, and open the successful result in the editor.",
          {"path": {"type": "string"}}, ["path"]),
]

INSTRUCTIONS = """You are the local SimpleCAD modeling Agent. Reply in the user's language.
Use tools to inspect this project's files and the SDK before editing. Work only
inside the project. Preserve unrelated work. Never invent successful execution.
Create marimo CAD notebooks with a PEP723 [tool.simplecadapi] id/revision header;
parts and assemblies must have matching IDs. Use separate reusable part files.
Build each subassembly in its own notebook and load it with scad.use so
every nested assembly carries a definition. Paths are project-relative.
Read existing source first. Run the top assembly with run_model, repair errors,
and report actual results. No screenshots or substituted prebuilt models.
For texture finishes import set_render_appearance from simplecadapi.scene.presentation:
set_render_appearance(part, finish='brushed', roughness=.35, metalness=.85,
texture_scale=8, bump=.12, color=[.6,.65,.7]). Colors are linear RGB [0,1].
Finishes: plain/brushed/wood/grain/checker. This changes appearance only.
For real surface geometry use SDK modeling operations and verify geometry.
For motion import set_inspection_motion from the same module. Call it on the
finished assembly, AFTER solving; ordered ancestor-first joints use the authored
CAD rest frame, mm/degrees, normalized axes. Fields: id,label,kind(revolute or
prismatic),axis,origin,min,max,rest,targets,phase(optional). Targets are exact
preview node paths (node/root_id/component_id/...) or subtree prefixes. Each
ancestor targets all downstream moving nodes. Limits match the real mechanism.
set_inspection_motion(assembly,joints=[...],duration=8). Rest matches built pose.
Animation is kinematic inspection, not a collision/dynamics certification.
Use # ---- params: group ---- and # ui: slider(min,max,step=...,unit='mm') for
dimensions, so users can adjust them in the model's parameter window.
"""


class LocalTools:
    def __init__(self, root, on_model=None):
        self.root = Path(root).resolve()
        self.on_model = on_model
        self.read = set()

    def path(self, relative):
        if not isinstance(relative, str) or not relative or any(p.startswith(".") for p in Path(relative).parts):
            raise ValueError("Use a project Python or Markdown path")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or path.suffix not in {".py", ".md"}:
            raise ValueError("File is outside the editable project")
        return path

    def execute(self, name, arguments):
        if name == "list_files":
            files = []
            for folder, directories, names in os.walk(self.root):
                directories[:] = sorted(d for d in directories if not d.startswith(".") and d != "node_modules" and not (Path(folder) / d).is_symlink())
                for filename in sorted(names):
                    path = Path(folder) / filename
                    if not filename.startswith(".") and path.suffix in {".py", ".md"} and not path.is_symlink():
                        files.append(str(path.relative_to(self.root)).replace("\\", "/"))
                    if len(files) >= 500:
                        return files
            return files
        if name == "api_reference":
            import simplecadapi as scad
            from ..scene import presentation
            name = str(arguments.get("name", ""))
            value = getattr(scad, name, None) or getattr(presentation, name, None)
            if value is None:
                return [n for n in dir(scad) if name.lower() in n.lower() and not n.startswith("_")][:100]
            try:
                signature = str(inspect.signature(value))
            except (ValueError, TypeError):
                signature = ""
            return name + signature + "\n" + (inspect.getdoc(value) or "")[:16000]
        path = self.path(arguments.get("path"))
        if name == "read_file":
            if path.stat().st_size > 120000:
                raise ValueError("Source file is too large")
            self.read.add(path)
            return path.read_text(encoding="utf-8")
        if name == "edit_file":
            if path not in self.read:
                raise ValueError("Read the existing file before editing it")
            source = self.execute("read_file", {"path": arguments["path"]})
            old, new = arguments["old"], arguments["new"]
            if not isinstance(old, str) or not old or source.count(old) != 1 or not isinstance(new, str):
                raise ValueError("Expected one unique literal match")
            return self.execute("write_file", {"path": arguments["path"], "content": source.replace(old, new)})
        if name == "write_file":
            if path.exists() and path not in self.read:
                raise ValueError("Read the existing file before editing it")
            content = arguments.get("content")
            if not isinstance(content, str) or len(content.encode("utf-8")) > 120000:
                raise ValueError("Invalid source content")
            if path.suffix == ".py":
                compile(content, str(path), "exec")
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".agent-tmp")
            try:
                temporary.write_text(content, encoding="utf-8")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            self.read.add(path)
            return {"written": str(path.relative_to(self.root))}
        if name == "run_model":
            if path.suffix != ".py" or not path.is_file():
                raise ValueError("Choose a Python CAD notebook")
            script = """import json,sys
from simplecadapi.runtime import run_notebook
from simplecadapi.scene.preview import compile_preview
from simplecadapi.scene.presentation import motion_data
run=run_notebook(sys.argv[1],timeout=150)
scene=compile_preview(run.product)
ids=[n.node_id for n in scene.nodes]
if scene.motion:
 for joint in motion_data(scene.motion)['joints']:
  for target in joint['targets']:
   if not any(n==target or n.startswith(target+'/') for n in ids): raise ValueError('Missing motion target: '+target)
print(json.dumps({'nodes':ids,'definitions':len({n.definition_id for n in scene.nodes}),'instances':len(ids),'motion_joints':len((scene.motion or {}).get('joints',[]))}))
"""
            env = os.environ.copy()
            sdk = str(Path(__file__).resolve().parents[2])
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (sdk, env.get("PYTHONPATH"))))
            result = subprocess.run([sys.executable, "-c", script, str(path)], cwd=self.root, env=env,
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            if result.returncode:
                return {"ok": False, "error": (result.stderr + result.stdout)[-12000:]}
            if self.on_model:
                self.on_model(str(path.relative_to(self.root)))
            return {"ok": True, "report": result.stdout[-16000:]}
        raise ValueError("Unknown local tool")


def completion(response):
    """Collect streamed chat tool calls without depending on an idle HTTP body.

    Tool arguments can span many deltas. Execute only after a final finish_reason;
    interrupted or truncated replies must never execute half-written arguments.
    """
    from .direct_chat import _events
    message = {"role": "assistant", "content": ""}
    calls, finished, model = {}, False, None
    for event in _events(response):
        if event.get("type") == "response.completed":
            event = event["response"]
        if event.get("error"):
            raise CloudError("INVALID_RESPONSE")
        model = event.get("model") or model
        for choice in event.get("choices", [])[:1]:
            if "message" in choice:
                return event
            delta = choice.get("delta", {})
            message["content"] += delta.get("content") or ""
            if delta.get("reasoning_content"):
                message["reasoning_content"] = message.get("reasoning_content", "") + delta["reasoning_content"]
            for fragment in delta.get("tool_calls") or []:
                index = fragment["index"]
                call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if fragment.get("id"):
                    call["id"] = fragment["id"]
                function = fragment.get("function") or {}
                call["function"]["name"] += function.get("name") or ""
                call["function"]["arguments"] += function.get("arguments") or ""
            if choice.get("finish_reason") in {"stop", "tool_calls"}:
                finished = True
    if not finished:
        raise CloudError("INCOMPLETE_RESPONSE")
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    return {"model": model, "choices": [{"message": message}]}


def generate(client, rows, text):
    tools = LocalTools(client.root, client.on_model)
    messages = [{"role": "system", "content": INSTRUCTIONS}]
    messages += [{"role": m["role"], "content": m["parts"][0]["content"]["text"]} for m in rows[-20:]]
    messages.append({"role": "user", "content": text})
    for _ in range(32):
        payload = {"model": client.model, "messages": messages, "tools": TOOLS, "stream": True}
        # Retry only the unfinished completion, never a tool already executed.
        for attempt in range(3):
            try:
                reply = client._agent_request(payload)
                break
            except CloudError as error:
                if str(error) != "INCOMPLETE_RESPONSE" or attempt == 2:
                    raise
        try:
            message = reply["choices"][0]["message"]
            if not isinstance(message, dict) or message.get("role") != "assistant" or not isinstance(message.get("content", "") or "", str):
                raise ValueError()
            calls = message.get("tool_calls") or []
            if not isinstance(calls, list) or len(calls) > 32:
                raise ValueError()
            for call in calls:
                if not isinstance(call["id"], str) or not isinstance(call["function"]["name"], str) or not isinstance(call["function"]["arguments"], str):
                    raise ValueError()
        except (KeyError, TypeError, IndexError, ValueError):
            raise CloudError("INVALID_RESPONSE") from None
        yield {"model": reply.get("model") or client.model}
        if message.get("content"):
            yield {"text": message["content"] + "\n"}
        calls = message.get("tool_calls") or []
        if not calls:
            return
        messages.append({k: message[k] for k in ("role", "content", "tool_calls", "reasoning_content") if k in message})
        for call in calls:
            name = call["function"]["name"]
            yield {"tool": json.dumps({"name": name, "state": "running"})}
            try:
                arguments = json.loads(call["function"]["arguments"])
                result = tools.execute(name, arguments)
            except (OSError, ValueError, TypeError, SyntaxError, KeyError, subprocess.TimeoutExpired) as error:
                result = {"ok": False, "error": str(error)[-2000:]}
            content = json.dumps(result, ensure_ascii=False)
            failed = isinstance(result, dict) and result.get("ok") is False
            yield {"tool": json.dumps({"name": name, "state": "failed" if failed else "completed", "text": content[:2000]}, ensure_ascii=False)}
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
    raise CloudError("AGENT_STEP_LIMIT")
