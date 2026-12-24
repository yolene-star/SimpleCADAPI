"""File and notebook tools for explicitly enabled local CAD conversations."""
from __future__ import annotations

import hashlib
import inspect
import time
import json
import os
from pathlib import Path
import subprocess
import sys

from .physpace import CloudError
from . import agent_plan


def _tool(name, description, properties, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}}}


TOOLS = [
    _tool("plan_model", "Set or revise entry, ordered file stages, geometry checks and parameter sweeps.",
          agent_plan.PLAN_FIELDS, ["entry", "stages"]),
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
Reuse previous API results, including empty matches. Never repeat identical
queries. Batch independent lookups. For complex tasks, report short milestones
after each subassembly and validate completed work before moving on.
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
""" + agent_plan.GUIDE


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
            request = {k: arguments.get(k, []) for k in ("checks", "sweep")}
            env = os.environ.copy()
            sdk = str(Path(__file__).resolve().parents[2])
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (sdk, env.get("PYTHONPATH"))))
            env["PYTHONIOENCODING"] = "utf-8"
            # Python 3.10 lacks -P. Do not import the verifier from the project.
            command = [sys.executable, "-c", "import sys,runpy; sys.path.pop(0) if sys.path[0] == '' else None; "
                       "runpy.run_module('simplecadapi.editor.agent_geometry', run_name='__main__')", str(path)]
            result = subprocess.run(
                command,
                cwd=self.root, env=env, input=json.dumps(request), capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=480 if request["sweep"] else 180,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if result.returncode:
                return {"ok": False, "error": (result.stdout + result.stderr)[-12000:]}
            report = json.loads(result.stdout.rsplit("SCA_RESULT ", 1)[-1].splitlines()[0])
            if not report["ok"]:
                failures = [
                    {"mode": s["mode"], "check": request["checks"][r["index"]], **r} for s in report["samples"]
                    for r in s["checks"] if not r["ok"]
                ]
                return {"ok": False, "error": "geometry checks failed", "failures": failures[:20],
                        "report": report}
            if self.on_model:
                self.on_model(str(path.relative_to(self.root)))
            return {"ok": True, "report": report, "verified_checks": len(request["checks"]),
                    "scope": "Checked only reported samples and assertions. Not collision, dynamics or safety verification."}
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


ROUNDS_PER_STAGE = 32
MAX_STAGES = 3
RETRYABLE = {"INCOMPLETE_RESPONSE", "CONNECTION_TIMEOUT", "CONNECTION_FAILED",
             "HTTP 408", "HTTP 429", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504"}


def _progress(state, phase):
    return {"progress": json.dumps({"phase": phase, "round": state["round"], "steps": len(state["events"])})}


def _request(client, payload, state):
    for attempt in range(3):
        try:
            reply = client._agent_request(payload)
            break
        except CloudError as error:
            if str(error) == "RESPONSE_TOO_LARGE" and attempt == 0:
                payload = dict(payload, max_tokens=4096)
                payload["messages"] = [dict(payload["messages"][0], content=INSTRUCTIONS +
                    "\nLast reply exceeded the transport limit. Return ONE small edit only."), *payload["messages"][1:]]
                yield _progress(state, "retry")
                continue
            if str(error) not in RETRYABLE or attempt == 2:
                raise
            yield _progress(state, "retry")
            time.sleep(2 ** attempt)
    try:
        message = reply["choices"][0]["message"]
        if (not isinstance(message, dict) or message.get("role") != "assistant"
                or not isinstance(message.get("content") or "", str)):
            raise ValueError()
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list) or len(calls) > 32:
            raise ValueError()
        for call in calls:
            if not all(isinstance(item, str) for item in
                       (call["id"], call["function"]["name"], call["function"]["arguments"])):
                raise ValueError()
    except (KeyError, TypeError, IndexError, ValueError):
        raise CloudError("INVALID_RESPONSE") from None
    return message, reply.get("model") or client.model


def _fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _compact(state):
    # Keep complete assistant/tool pairs and the most recent eight rounds.
    messages = state["messages"]
    starts = [i for i, m in enumerate(messages) if m.get("tool_calls")]
    if len(starts) <= 1:
        return
    # A large tool batch can cost more context than many small rounds.
    # Drop whole rounds only, never split a tool call from its response.
    keep = min(len(starts), 8)
    while keep > 1 and len(json.dumps(messages[starts[-keep]:], ensure_ascii=False)) > 80000:
        keep -= 1
    if keep == len(starts):
        return
    summary = {"files": sorted(state["files"]), "queries": sorted(state["refs"]),
               "milestones": [note[:500] for note in state["notes"][-6:]],
               "recent_results": [e["name"] + ":" + e["state"] for e in state["events"][-32:]]}
    note = "Continuing the same task. Re-read files as needed. Prior work: " + json.dumps(summary, ensure_ascii=False)
    messages[starts[0]:starts[-keep]] = []
    messages[starts[0] - 1]["content"] = state["prompt"] + "\n\n" + note
    # Results outside the window can be supplied again from the local cache.
    state["shown"] = []


def generate(client, rows, text, state, save):
    tools = LocalTools(client.root, client.on_model)
    if not state:
        messages = [{"role": "system", "content": INSTRUCTIONS}]
        messages += [{"role": m["role"], "content": m["parts"][0]["content"]["text"]} for m in rows[-20:]]
        messages.append({"role": "user", "content": text})
        state.update(prompt=text, messages=messages, round=0, notes=[], events=[], files={}, refs={}, shown=[], pending=[], repeats=0)
    else:
        state["repeats"] = state["fail_count"] = state["final_attempts"] = state["stalled"] = 0
        if state.get("entry"):
            state["dirty"] = True
        yield _progress(state, "resume")
        if state["notes"]:
            yield {"text": "\n".join(state["notes"]) + "\n"}
        for event in state["events"]:
            yield {"tool": json.dumps(event, ensure_ascii=False)}
        for name, digest in list(state["files"].items()):
            path = tools.path(name)
            if path.is_file() and _fingerprint(path) == digest:
                tools.read.add(path)
            else:
                del state["files"][name]
                state["messages"][0]["content"] = INSTRUCTIONS + "\nProject files changed. Re-read before editing."
    messages = state["messages"]
    for _ in range(ROUNDS_PER_STAGE * MAX_STAGES):
        if not state["pending"]:
            continuing = state["round"] and state["round"] % ROUNDS_PER_STAGE == 0
            if continuing or len(json.dumps(messages, ensure_ascii=False)) > 100_000:
                _compact(state)
            yield _progress(state, "continue" if continuing else "plan")
            guidance = agent_plan.guidance(state, tools)
            context = [dict(messages[0], content=messages[0]["content"] + guidance), *messages[1:]]
            available = TOOLS
            if state.get("lookups", 0) >= 16:
                available = [tool for tool in TOOLS if tool["function"]["name"] != "api_reference"]
            payload = {"model": client.model, "messages": context, "tools": available, "stream": True}
            message, model = yield from _request(client, payload, state)
            calls = message.get("tool_calls") or []
            if not calls:
                if state.get("entry") and (state.get("dirty") or agent_plan.pending(state, tools)):
                    state["final_attempts"] = state.get("final_attempts", 0) + 1
                    if state["final_attempts"] > 2:
                        raise CloudError("AGENT_UNVERIFIED")
                    messages[0]["content"] = INSTRUCTIONS + "\nFinish the missing files and call run_model on the entry before replying."
                    yield _progress(state, "repair")
                    continue
                if not message.get("content"):
                    raise CloudError("INCOMPLETE_RESPONSE")
                yield {"model": model}
                yield {"text": message["content"] + "\n"}
                return
            messages.append({k: message[k] for k in ("role", "content", "tool_calls", "reasoning_content") if k in message})
            state.update(pending=list(calls), round=state["round"] + 1, duplicate_only=True)
            if message.get("content"):
                state["notes"].append(message["content"])
            save(state)
            yield {"model": model}
            if message.get("content"):
                yield {"text": message["content"] + "\n"}
        while state["pending"]:
            call = state["pending"][0]
            name = call["function"]["name"]
            stage = agent_plan.pending(state, tools)
            yield {"tool": json.dumps({"name": name, "state": "running", "stage": stage and stage["label"]})}
            args = {}
            try:
                args = json.loads(call["function"]["arguments"])
                if not isinstance(args, dict):
                    raise ValueError("Expected tool arguments")
                if name == "plan_model":
                    state["duplicate_only"] = False
                    plan = agent_plan.plan(tools, args)
                    state.update(plan=plan, entry=plan["entry"], dirty=True)
                    result = {"entry": plan["entry"], "next_stage": agent_plan.pending(state, tools),
                              "checks": len(plan["checks"]), "sweep": plan["sweep"]}
                elif name == "api_reference":
                    state["lookups"] = state.get("lookups", 0) + 1
                    query = str(args.get("name", "")).strip()
                    if query not in state["refs"]:
                        state["refs"][query] = tools.execute(name, {"name": query})
                    if query in state["shown"]:
                        result = {"cached": query, "hint": "Use the earlier result. Try a different name or proceed."}
                    else:
                        state["duplicate_only"] = False
                        state["shown"].append(query)
                        result = state["refs"][query]
                else:
                    state["duplicate_only"] = False
                    if name in {"edit_file", "write_file"}:
                        path = tools.path(args.get("path")).relative_to(tools.root).as_posix()
                        args["path"] = path
                        if not state.get("plan") and name == "write_file" and "[tool.simplecadapi]" in str(args.get("content")):
                            if path == "main.py" or "/" in path:
                                raise ValueError("Call plan_model first with entry, stages, sweep and geometry checks.")
                    if name == "run_model":
                        path = tools.path(args.get("path")).relative_to(tools.root).as_posix()
                        args = {"path": path}
                        if state.get("last_failed_run") == path:
                            raise ValueError("Unchanged failed model. Edit the cause before rerunning.")
                        if path == state.get("entry") and state.get("plan"):
                            args.update(checks=state["plan"]["checks"], sweep=state["plan"]["sweep"])
                    result = tools.execute(name, args)
                    if name in {"read_file", "write_file", "edit_file"}:
                        path = tools.path(args["path"])
                        state["files"][path.relative_to(tools.root).as_posix()] = _fingerprint(path)
            except (OSError, ValueError, TypeError, SyntaxError, KeyError, subprocess.TimeoutExpired) as error:
                result = {"ok": False, "error": str(error)[-2000:]}
            agent_plan.record(state, name, args if isinstance(args, dict) else {}, result)
            content = json.dumps(result, ensure_ascii=False)
            failed = isinstance(result, dict) and result.get("ok") is False
            event = {"name": name, "state": "failed" if failed else "completed", "text": content[:2000]}
            state["events"].append(event)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
            state["pending"].pop(0)
            if not state["pending"]:
                state["repeats"] = state["repeats"] + 1 if state["duplicate_only"] else 0
            save(state)
            yield {"tool": json.dumps(event, ensure_ascii=False)}
        if state.get("fail_count", 0) >= 3 or state.get("stalled", 0) >= 8:
            raise CloudError("AGENT_REPAIR_LIMIT")
        if state.get("lookups", 0) >= 32:
            raise CloudError("AGENT_REPAIR_LIMIT")
        if state["repeats"] >= 3:
            raise CloudError("AGENT_REPEATED_QUERY")
    raise CloudError("AGENT_STEP_LIMIT")
