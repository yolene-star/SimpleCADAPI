"""File and notebook tools for explicitly enabled local CAD conversations."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from . import assembly_guidance, response_stream, sketch_feedback
from .assembly_delivery import static_summary
from .assembly_progress import REFERENCES, AssemblyProgress
from .fit_requirements import fit_request
from .flange_edits import flange_request
from .model_acceptance import requirements
from .modeling_skill import INITIAL, MAX_PAGES, REPAIR, TARGET, ModelingSkill
from .physpace import CloudError
from .plate_requirements import plate_request, question
from .probe_budget import ASSEMBLY, EXHAUSTED, SINGLE, ProbeBudget
from .scratch import Scratch
from .tool_efficiency import ComponentCache, ReferenceCache, compact_messages

# Existing SDK callers and trace tools import these two helpers here.
completion = response_stream.completion
token_usage = response_stream.token_usage
MAX_ROUNDS = 32
POSITION_EDIT = re.compile(
    r"沿\s*[+−-]?\s*[XYZ]\s*(?:方向)?\s*(?:平移|移动|进给)\s*\d|间距(?:从|由)\s*\d",
    re.IGNORECASE,
)
UNVERIFIED_POSITION = "缺少可比的初始位置、明确的零件对应关系或目标位移实测记录，未核对位移。"


def _joint_poses(value):
    """Normalize a single joint map before hashing, then use the usual worker checks."""
    if isinstance(value, dict) and value:
        value = [value]
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError('Expected up to 8 joint poses, e.g. [{"shaft_rotation": 90}]')
    for sample in value:
        if not isinstance(sample, dict):
            raise TypeError("Each pose must map joint IDs to numeric positions.")
        for joint, position in sample.items():
            if not isinstance(joint, str) or not joint.strip():
                raise ValueError("Expected a nonempty joint ID.")
            if (
                type(position) not in (int, float)
                or not -sys.float_info.max <= position <= sys.float_info.max
            ):
                raise ValueError("Expected a finite numeric joint position.")
    return value


def _position_verified(tools, report):
    """A collision check alone cannot certify a requested displacement."""
    change = tools.targets.get("placement_change")
    if not change:
        return not POSITION_EDIT.search(tools.prompt)
    pose = report.get("placement", {})
    exported = report.get("step_valid") or report.get("step")
    if exported and pose.get("step_matches_static") is not True:
        return False
    if change["static_required"] and (
        pose.get("static_match") is not True
        or (exported and pose.get("step_match") is not True)
    ):
        return False
    return not change.get("sample_required") or pose.get("sample_match") is not None


def _tool(name, description, properties, required=()):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}}}


TOOLS = [
    _tool("list_files", "List editable Python and Markdown files in this CAD project.", {}),
    _tool("read_file", "Read one project source file.", {"path": {"type": "string"}}, ["path"]),
    _tool("edit_file", "Replace one unique literal substring in a previously read file. Read the updated file after external changes.",
          {k: {"type": "string"} for k in ("path", "old", "new")}, ["path", "old", "new"]),
    _tool("write_file", "Write a complete UTF-8 Python or Markdown file. Read existing files first. Put disposable component_only trials under scratch/.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _tool("api_reference", "Inspect one SDK name or batch up to 8. Signatures and examples first. Query notebook for a valid file header.",
          {"full": {"type": "boolean", "description": "Return full documentation or up to 100 partial-name matches (default 12)."},
           "name": {"type": "string"}, "names": {"type": "array", "items": {"type": "string"},
           "minItems": 1, "maxItems": 8, "description": "Use names instead of name for a batch."}}),
    _tool("run_model", "Execute a project notebook, validate its product and motion targets, and open the successful result in the editor.",
          {"path": {"type": "string"},
           "interference": {"type": "boolean", "description": "Check assembly solid overlaps at the current pose."},
           "poses": {"type": "array", "maxItems": 8, "items": {"type":"object","additionalProperties":{"type":"number"}},
                     "description":"Extra interference samples by motion joint ID, in degrees or mm. Omitted joints stay at rest."},
           "component_only": {"type": "boolean",
           "description": "True for an intermediate component. Skips whole-model dimensions and cannot verify final delivery."}}, ["path"]),
]

INSTRUCTIONS = """You are the local SimpleCAD modeling Agent. Reply in the user's language.
Use tools to inspect this project's files and the SDK before editing. Work only
inside the project. Preserve unrelated work. Never invent successful execution.
Create marimo CAD notebooks with a PEP723 [tool.simplecadapi] id/revision header;
parts and assemblies must have matching IDs. Use separate reusable part files.
Build each subassembly in its own notebook and load it with scad.use so
every nested assembly carries a definition. File tools and run_model take paths
from the project root. scad.use paths are relative to the calling notebook:
in assemblies/unit.py use scad.use("../parts/piece.py") for parts/piece.py.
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
    def __init__(self, root, on_model=None, *, prompt=""):
        self.prompt = prompt
        self.targets = requirements(prompt)
        self.changed = set()
        self.run_error = None
        self.root = Path(root).resolve()
        self.on_model = on_model
        self.read = set()
        self.component_cache = ComponentCache()
        self.reference_cache = ReferenceCache()
        self.scratch = Scratch()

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
            return self.reference_cache.query(arguments)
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
            existed = path.exists()
            if existed and path not in self.read:
                raise ValueError("Read the existing file before editing it")
            content = arguments.get("content")
            if not isinstance(content, str) or len(content.encode("utf-8")) > 120000:
                raise ValueError("Invalid source content")
            result = {"written": str(path.relative_to(self.root))}
            if path.suffix == ".py":
                from .preflight import write_feedback
                compile(content, str(path), "exec")
                result.update(write_feedback(
                    content, assembly=assembly_guidance.enabled(),
                    docker=os.environ.get("SCA_AGENT_EXECUTION") == "docker",
                ))
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + ".agent-tmp")
            try:
                temporary.write_text(content, encoding="utf-8")
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
            self.read.add(path)
            if path.suffix == ".py":
                relative = path.relative_to(self.root).as_posix()
                self.changed.add(relative)
                self.scratch.wrote(relative, created=not existed)
            return result
        if name == "run_model":
            if path.suffix != ".py" or not path.is_file():
                raise ValueError("Choose a Python CAD notebook")
            from .preflight import diagnose
            if issue := diagnose(self.root, path):
                self.run_error = issue["error"]
                return issue
            # Load the verifier from this checkout before importing project code.
            script = (
                "import sys,runpy; sys.path.pop(0) if sys.path[0] == '' else None; "
                "runpy.run_module('simplecadapi.editor.model_acceptance', run_name='__main__')"
            )
            component = arguments.get("component_only", False)
            if not isinstance(component, bool):
                raise TypeError("component_only must be a boolean")
            targets = {} if component else self.targets.copy()
            poses = _joint_poses(arguments.get("poses", []))
            if poses:
                targets["poses"] = poses
            if arguments.get("interference") is True or poses:
                targets["interference"] = True
            revision = source_revision(self.root)
            from . import model_worker

            mode = os.environ.get("SCA_AGENT_EXECUTION", "local")
            key, cached = self.component_cache.lookup(
                self.root, path, revision, mode, component, targets, self.targets
            )
            if cached is not None:
                if source_revision(self.root) != revision:
                    raise ValueError("Project changed during rebuild")
                self.scratch.run(path.relative_to(self.root).as_posix(), component)
                return cached
            step = None
            if mode == "docker":
                try:
                    result, step = model_worker.execute(self.root, path, targets)
                except (TimeoutError, subprocess.TimeoutExpired) as error:
                    return {"ok": False, "code": "WORKER_TIMEOUT", "error": str(error)}
                except (OSError, RuntimeError) as error:
                    return {"ok": False, "code": "WORKER_FAILED", "error": str(error)}
            elif mode == "local":
                with tempfile.TemporaryDirectory() as tmp:
                    env = model_worker.environment(tmp)
                    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
                    result = subprocess.run(
                        [sys.executable, "-c", script, str(path)],
                        cwd=self.root, env=env, check=False, input=json.dumps(targets),
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=180,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                    )
            else:
                raise ValueError("Unknown SCA_AGENT_EXECUTION mode")
            if result.returncode:
                self.run_error = result.stderr + result.stdout
                return notebook_error(self.run_error)
            lines = result.stdout.strip().splitlines()
            if not lines or not lines[-1].startswith("SCA_ACCEPTANCE "):
                raise ValueError("Missing model acceptance report")
            report = json.loads(lines.pop().removeprefix("SCA_ACCEPTANCE "))
            # Follow the SDK verifier-scripts convention. Never promote notebook
            # claims to the host's independently measured checks.
            from .task_trace import sanitize

            observations = []
            for line in lines:
                if line.startswith("FAIL "):
                    return {"ok": False, "error": "Notebook verifier: " + sanitize(line[:400])}
                if line.startswith("PASS ") and len(observations) < 16:
                    observations.append(sanitize(line[:240]))
            if observations:
                report["notebook_checks"] = observations
            if revision != source_revision(self.root):
                raise ValueError("Project changed during rebuild")
            failed = [check for check in report["checks"] if not check["ok"]]
            if not component and not failed and not _position_verified(self, report):
                # Reject before capturing a checkpoint, even for an older worker
                # that returned only collision measurements.
                return {
                    "ok": False,
                    "code": "UNVERIFIED_POSITION",
                    "error": UNVERIFIED_POSITION,
                    "path": path.relative_to(self.root).as_posix(),
                    "revision": revision,
                    "report": report,
                }
            if failed:
                return {
                    "ok": False,
                    "error": "Geometry mismatch",
                    "path": path.relative_to(self.root).as_posix(),
                    "revision": revision,
                    "failures": failed,
                    "report": report,
                }
            relative = path.relative_to(self.root).as_posix()
            self.scratch.run(relative, component)
            ignored = set() if component else self.scratch.unused(report["sources"])
            missing = self.changed.difference(report["sources"], ignored)
            if not component and missing:
                return {"ok": False, "error": "Entry does not include all edited Python files",
                        "missing": sorted(missing)}
            if ignored and mode == "docker":
                # A probe could still affect Python imports. Validate the exact
                # deliverable in a clean copy, with no trials or earlier STEP files.
                return self._without_trials(arguments, revision, ignored)
            if step is not None and not component:
                from ..versioning.store import atomic_write

                folder = self.root / ".accepted" / revision
                if folder.resolve() != folder:
                    raise ValueError("Linked output directory")
                artifact = folder / (uuid.uuid4().hex + ".step")
                atomic_write(artifact, step)
                report["step"] = artifact.relative_to(self.root).as_posix()
                report["step_sha256"] = hashlib.sha256(step).hexdigest()
            if mode == "local" and self.on_model and not component:
                self.on_model(str(path.relative_to(self.root)))
            return self.component_cache.store(key, {
                "ok": True,
                "path": path.relative_to(self.root).as_posix(),
                "revision": revision,
                "component_only": component,
                "report": report,
            })
        raise ValueError("Unknown local tool")

    def _without_trials(self, arguments, revision, ignored):
        from ..versioning.store import atomic_write, safe_path
        from . import model_worker

        with tempfile.TemporaryDirectory(prefix=".delivery-", dir=self.root) as tmp:
            folder = Path(tmp)
            model_worker._materialize(folder, {
                k: v for k, v in model_worker.sources(self.root).items() if k not in ignored
            })
            clean = LocalTools(folder, prompt=self.prompt)
            clean.targets = self.targets.copy()
            clean.changed = self.changed.difference(ignored)
            result = clean.execute("run_model", arguments)
            self.run_error = clean.run_error
            if source_revision(self.root) != revision:
                raise ValueError("Project changed during rebuild")
            if result["ok"]:
                step = result["report"]["step"]
                atomic_write(safe_path(self.root, step), safe_path(folder, step).read_bytes())
                result["working_revision"] = revision
                result["excluded_trials"] = sorted(ignored)
            return result


def notebook_error(detail):
    """Explain common notebook format errors without altering the source or retrying."""
    result = {"ok": False, "error": detail[-12000:]}
    if sketch := sketch_feedback.diagnose(detail.replace("\r\n", "\n")):
        return {"ok": False, **sketch, "error": result["error"]}
    if assembly_guidance.enabled() and (hint := assembly_guidance.repair_hint(detail)):
        return {**result, "diagnostic": hint}
    if "ArtifactValidationError: revision_invalid" in detail:
        result["diagnostic"] = (
            'The [tool.simplecadapi] revision must be a TOML string, e.g. '
            '# revision = "r1". Use 1-128 ASCII characters, starting with a letter '
            'or digit, followed by letters, digits, dots, underscores, + or -.'
        )
    elif "NonMarimoPythonScriptError:" in detail:
        result["diagnostic"] = (
            "The file was not recognized as a marimo notebook. A plain Python "
            "script with a PEP 723 header alone is insufficient. Check for import "
            "marimo, app = marimo.App() and @app.cell functions."
        )
    return result


def source_revision(root):
    """Fingerprint project Python sources, excluding editor state and virtual environments."""
    digest = hashlib.sha256()
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in {"node_modules", "__pycache__"}
            and not (Path(folder) / d).is_symlink()
        )
        for name in sorted(files):
            path = Path(folder) / name
            if (
                name.endswith(".py")
                and not name.startswith(".")
                and not path.is_symlink()
            ):
                digest.update(path.relative_to(root).as_posix().encode() + b"\0")
                with path.open("rb") as source:
                    for block in iter(lambda: source.read(65536), b""):
                        digest.update(block)
                digest.update(b"\0")
    return digest.hexdigest()


class ModelOutcome:
    """Record evidence for this turn without directing the model's next tool call."""

    def __init__(self):
        self.last_good = None
        self.ended_with_whole = False
        self.wrote_notes = False
        self.rechecked_components = set()
        self.failure = None
        self.failure_details = {}

    def record(self, name, args, result):
        if name in {"write_file", "edit_file"}:
            written = str(result.get("written", "")).replace("\\", "/")
            if written.endswith(".md") and written == str(args.get("path")).replace("\\", "/"):
                self.wrote_notes = True
                return  # Notes do not change the validated sources or STEP.
        if name == "run_model" and result.get("ok") and result["component_only"]:
            # Never substitute a part STEP for the frozen assembly. Target
            # selection is fixed for the turn. A changed or failed run is sticky.
            good = self.last_good
            if (
                not self.failure and good and self._checked_delivery()
                and result["path"] != good["path"]
                and result["path"] in good["report"].get("sources", ())
                and result.get("revision") == good.get("working_revision", good["revision"])
                and result["report"].get("step_valid") is True
                and not args.get("poses")
            ):
                self.rechecked_components.add(result["path"])
                return
            self.ended_with_whole = False
            if not self.failure or (not good and not self.failure_details):
                self.failure = "只检查了子零件，尚未验证完整模型。"
            return
        self.ended_with_whole = False
        if isinstance(result, dict) and result.get("code") == EXHAUSTED:
            return
        if name in {"write_file", "edit_file"} and str(args.get("path", "")).endswith(
            ".py"
        ):
            self.failure_details = {}
            if "written" in result:
                self.failure = "源码已修改，尚未重新运行。"
            else:
                self.failure = "源码修改失败，请查看工具记录。"
        if name == "run_model":
            self.failure_details = {}
            if not result.get("ok"):
                self.failure_details = {
                    k: result[k]
                    for k in ("path", "revision", "failures", "missing", "code", "line", "diagnostic", "sketch")
                    if k in result
                }
                if coverage := result.get("report", {}).get("coverage"):
                    self.failure_details["coverage"] = coverage
                if pose := result.get("report", {}).get("placement"):
                    self.failure_details["placement"] = {
                        k: pose[k] for k in (
                            "has_motion", "sample_required", "sample_match",
                            "static_required", "static_match", "step_match", "step_matches_static"
                        ) if k in pose
                    }
                self.failure = (
                    "当前入口未覆盖本轮修改的所有 Python 文件。"
                    if result.get("missing")
                    else "模型运行或几何检查失败，请查看 run_model 记录。"
                )
            else:
                self.rechecked_components.clear()
                self.last_good = result
                self.failure = None
                self.ended_with_whole = True

    def _checked_delivery(self):
        """The most recent complete build must carry its own delivery evidence."""
        good = self.last_good
        if not good:
            return False
        report = good["report"]
        return bool(
            not good["path"].startswith("scratch/")
            and good["path"] != "probe.py"
            and report.get("step_valid") is True
            and report.get("step") and report.get("step_sha256")
            and report["checks"] and all(c.get("ok") is True for c in report["checks"])
            and report.get("coverage", {}).get("status", "full") == "full"
            and not report.get("coverage", {}).get("unverified")
        )

    def finish(self, tools, reply, *, limit=False, rounds=MAX_ROUNDS, automatic=False):
        good = self.last_good
        if limit and self.wrote_notes and not (self.failure or good):
            self.failure = "仅写入了文档，尚未验证完整模型。"
        if not (self.failure or good):
            if limit:
                raise CloudError("AGENT_STEP_LIMIT")
            if not reply:
                return
            # A provider can also claim completion without making any tool calls.
            requested = re.search(
                r"^(?:请|帮我|请帮我)?(?:建模|生成|创建|制作|画一个|做一个|新建|(?:make|create|build|model)\b)",
                tools.prompt.strip(),
                re.IGNORECASE,
            )
            claimed = re.search(
                r"已(?:经)?(?:完成|建好|生成|创建|建模)|建模成功|\b(done|completed|created|built)\b",
                reply,
                re.IGNORECASE,
            )
            if not (
                (requested or "plate" in tools.targets or "flange" in tools.targets)
                and claimed
            ):
                yield {"text": reply + "\n"}
                return
            self.failure = "本轮没有运行模型。"
        reason = self.failure
        missing_position = (
            self.failure_details.get("code") == "UNVERIFIED_POSITION"
            or any(c.get("feature") == "position_reference" for c in self.failure_details.get("failures", ()))
            or (good and not reason and not _position_verified(tools, good["report"]))
        )
        if missing_position:
            reason = UNVERIFIED_POSITION
        if good and not reason and source_revision(tools.root) != good.get("working_revision", good["revision"]):
            reason = "运行后源码发生变化，请重新验证。"
        if limit and (reason or not self.ended_with_whole or not self._checked_delivery()):
            reason = f"已达到 {rounds} 轮上限。" + (reason or "")
        evidence = {
            "status": "failed"
            if reason
            else "checked"
            if good["report"]["checks"]
            else "built"
        }
        if good:
            evidence.update(
                entry=good["path"],
                revision=good["revision"],
                checks=good["report"]["checks"],
            )
            if not reason:
                if automatic:
                    evidence["auto_delivered"] = True
                if self.rechecked_components:
                    evidence["rechecked_components"] = sorted(self.rechecked_components)
                if limit:
                    evidence["finished_at_limit"] = True
                for field in ("coverage", "placement"):
                    if field in good["report"]:
                        evidence[field] = good["report"][field]
        if missing_position:
            evidence["coverage"] = {"status": "partial", "unverified": ["目标位移"]}
        if not reason and "step" in good["report"]:
            evidence.update(step=good["report"]["step"], step_sha256=good["report"]["step_sha256"])
        if reason and "flange" in tools.targets and not tools.targets["flange"].get("angles"):
            evidence["pending_flange"] = tools.targets["flange"]
        if not reason and "flange" in tools.targets:
            evidence["flange"] = dict(tools.targets["flange"])
            evidence["flange"].setdefault(
                "angles",
                [c["angle"] for c in evidence["checks"] if c["feature"] == "pcd"],
            )
            evidence["volume"] = good["report"]["volume"]
        if reason:
            evidence["reason"] = reason
            if self.failure_details:
                evidence["failed_run"] = self.failure_details
                failures = self.failure_details.get("failures", [])
                if failures and failures[0]["feature"] != "position_reference":
                    first = failures[0]
                    if first.get("pair") and first["actual"] is not None:
                        reason += f" 有 {len(failures)} 项未通过。姿态 {first.get('pose')} 下，{' 与 '.join(first['pair'])} 重叠 {first['actual']:.3f} mm³。"
                    elif first["actual"] is None or first["expected"] is None:
                        reason += f" {first['feature']} 缺少明确目标或无法测量。"
                    else:
                        reason += f" {first['feature']} 的目标值为 {first['expected']}，实测值为 {first['actual']}。"

            text = "本次建模未通过验收。" + reason
            if "sketch" in self.failure_details:
                text += " " + self.failure_details["diagnostic"]
            if good:
                text += f" 上次有效运行：{good['path']}（{good['revision'][:12]}）。"
        elif evidence["status"] == "built":
            text = f"{good['path']} 已重建，实体有效。尚未核对任务尺寸或特征。"
        else:
            text = f"{good['path']} 已重建，已通过 {len(evidence['checks'])} 项实测。仅验证工具记录中列出的项目。"
        if evidence.get("rechecked_components"):
            text += " 已复查同一版本的子装配或零件，交付文件仍为整机。"
        if evidence.get("finished_at_limit"):
            text += f" 已在第 {rounds} 轮完成整机验收。"
        yield {
            "tool": json.dumps(
                {
                    "name": "model_acceptance",
                    "state": "failed" if reason else "completed",
                    "text": json.dumps(evidence, ensure_ascii=False),
                },
                ensure_ascii=False,
            )
        }
        if (good and any("pose" in c for c in good["report"]["checks"])) or any(
            "pose" in c for c in self.failure_details.get("failures", [])
        ):
            text += " 干涉仅覆盖已记录的姿态，未验证连续运动。"
        if not reason and "step" in evidence:
            text += " 已在隔离环境重开 STEP，交付路径见验收记录。"
        placement = evidence.get("placement") or self.failure_details.get("placement", {})
        if placement.get("has_motion"):
            text += " 关节采样与静态建模位姿分开记录。"
            if "step" in evidence:
                text += " STEP 保存的是静态建模位姿。"
            if placement.get("sample_match") is not None and placement.get("static_match") is False:
                text += " 采样已达到指定位移，静态模型仍未到达目标位置。"
        if placement.get("step_match") is True:
            text += " 已重开 STEP 并逐件核对目标位置。"
        elif placement.get("step_matches_static") is False:
            text += " 重开的 STEP 与建模位姿不一致。"
        elif placement.get("step_match") is False and placement.get("static_required"):
            text += " 重开的 STEP 未达到要求的交付位置。"
        if evidence.get("coverage", {}).get("status") == "partial":
            pending = evidence["coverage"]["unverified"] or ["尚无可核对的明确尺寸或装配关系"]
            text += " 验收范围有限。未验收项目包括" + "、".join(pending) + "。"
        if not reason and reply:
            text += "\n\n" + reply
        yield {"text": text + "\n"}


def system_prompt(skill):
    return INSTRUCTIONS + "\n" + skill.instructions()


def skill_tool(skill):
    return _tool(
        "read_skill",
        "Choose a workflow to receive its complete required batch before editing or running. "
        "Batch relevant Read when or SDK pages. The first read is complete. "
        "Use the retained rules instead of repeating a query.",
        {"workflow": {"type": "string", "enum": list(skill.routes)},
         "full": {"type": "boolean", "description": "Reopen a folded page only if a specific detail is missing."},
         "pages": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                   "maxItems": MAX_PAGES, "description": "Markdown paths relative to references/."}},
    )


def available_tools(read_skill, selected):
    return [read_skill] + [
        tool for tool in TOOLS
        if selected or tool["function"]["name"] in {"list_files", "read_file", "api_reference"}
    ]


def remaining_requests(step: int, left: int | None) -> int:
    internal = max(0, MAX_ROUNDS - step + 1)
    return internal if left is None else max(0, min(internal, left))


def generate(client, rows, text, *, trace=None, stage=None, on_verified=None,
             resumed=None, baseline=None, original=None):
    from .placement_change import placement_request

    tools = LocalTools(stage or client.root, client.on_model, prompt=text)
    tools.changed.update(getattr(trace, "restored_sources", ()))
    if resumed and resumed["kind"] == "draft":
        for name in getattr(trace, "restored_new", ()):
            tools.scratch.wrote(name, created=True)
        if getattr(trace, "tested_probe", False):
            tools.scratch.run("probe.py", True)
    if stage is not None and trace is not None:
        trace.scratch = tools.scratch
    if change := placement_request(rows, text, baseline=baseline, original=original):
        tools.targets["placement_change"] = change
    image = getattr(trace, "image_plate", None)
    fit = fit_request(rows, text) if not image else None
    spec = plate_request(rows, text) if not (fit or image) else None
    if image:
        yield {"tool": json.dumps({
            "name": "image_plate", "state": "completed",
            "text": json.dumps(dict(image, ready="plate" in image), ensure_ascii=False)
        }, ensure_ascii=False)}
        if "question" in image:
            yield {"text": image["question"] + "\n"}
            return
        tools.targets = {"plate": image["plate"]}
        text += ("\n本地俯视图测量，原点在板中心，X 向右，Y 向上，孔均沿 Z 贯穿。"
                 "孔径及孔心来自图片，单位 mm。按以下尺寸创建可编辑实体。PLATE_MM="
                 + json.dumps(image["plate"]))
    elif fit:
        yield {"tool": json.dumps({
            "name": "fit_requirements", "state": "completed",
            "text": json.dumps(fit, ensure_ascii=False),
        }, ensure_ascii=False)}
        if not fit["ready"]:
            yield {"text": fit["question"] + "\n"}
            return
        tools.targets = {k: v for k, v in tools.targets.items()
                         if k in ("placement_change", "tolerance", "allowed")}
        tools.targets.update(interference=True, assembly={
            "groups": [], "instances": 2,
            "fit": dict(fit["confirmed_mm"], kind=fit["kind"]),
            "unverified": ["尚未实测的装配条件"],
        })
        text += "\n已确认轴套配合（mm），按以下条件执行：" + json.dumps(tools.targets["assembly"]["fit"])
    elif spec:
        yield {
            "tool": json.dumps(
                {
                    "name": "plate_requirements",
                    "state": "completed",
                    "text": json.dumps(spec, ensure_ascii=False),
                }
            )
        }
        if not spec["ready"]:
            yield {"text": question(spec) + "\n"}
            return
        plate = dict(spec["confirmed_mm"], count=spec["count"])
        tools.targets = {
            k: v
            for k, v in tools.targets.items()
            if k in ("interference", "tolerance", "allowed")
        }
        tools.targets["plate"] = plate
        text += (
            "\n已确认矩形板参数（mm），长沿 X、宽沿 Y、厚沿 Z。"
            "一个孔居中，四孔按四角对称布置，edge 为孔心到相邻两边的距离。"
            + json.dumps(plate)
        )
    elif flange := flange_request(rows, text):
        tools.targets = {
            k: v for k, v in tools.targets.items() if k in ("interference", "allowed")
        }
        tools.targets["flange"] = flange
        text += (
            "\n本轮法兰验收目标（mm），extra_hole 为额外通孔的 [X,Y,直径]。"
            + json.dumps({k: v for k, v in flange.items() if k != "angles"})
        )
    outcome = ModelOutcome()
    sketches = sketch_feedback.SketchProgress()
    progress = AssemblyProgress(text, resumed, MAX_ROUNDS, plate=image and image["plate"])
    budget = ProbeBudget(tools, limit=MAX_ROUNDS, image_plate=progress.active(SINGLE))
    skill = ModelingSkill()
    read_skill = skill_tool(skill)
    if trace:
        trace.record("skill", target=TARGET, mode="unattended", pages=list(INITIAL))
    messages = [{"role": "system", "content": system_prompt(skill)}]
    messages += [
        {"role": m["role"], "content": m["parts"][0]["content"]["text"]}
        for m in rows[-20:]
    ]
    if resumed:
        if resumed["kind"] == "checkpoint":
            context = f"当前目录已载入本会话上轮通过整机检查的副本，入口为 {resumed['entry']}。"
        else:
            context = "当前目录已载入本会话未通过验收的草稿。"
        text = context + "本轮需重新运行整机。\n" + text
    messages.append({"role": "user", "content": text})
    balance = getattr(client, "remaining_attempts", None)
    rounds = 0
    for step in range(1, MAX_ROUNDS + 1):
        # Rebuild the hint after a retry without advancing progress twice.
        lookups = progress.lookups
        for attempt in range(3):
            remaining = remaining_requests(step, balance() if balance else None)
            if remaining == 0:
                if trace:
                    trace.record("budget_exhausted", rounds=rounds, before_retry=bool(attempt))
                if attempt or not rounds:
                    outcome.failure = "可用模型请求已耗尽，未发送下一次请求。"
                break
            budget.limit = progress.limit = step + remaining - 1
            progress.lookups = lookups
            available = available_tools(read_skill, skill.selected)
            outgoing = compact_messages(messages, skill=skill)
            state = progress.prepare(skill.selected, step, outgoing, available)
            allowed = {tool["function"]["name"] for tool in available}
            payload = {
                "model": client.model,
                "messages": outgoing,
                "tools": available,
                "stream": True,
            }
            # A received HTTP response may already be billed. Never replay it.
            started = time.monotonic()
            try:
                reply = client._agent_request(payload)
                if trace:
                    trace.record("provider", attempt=attempt + 1, remaining=remaining,
                                 model=reply.get("model") or client.model,
                                 assembly_progress=state,
                                 skill_context=skill.context_stats,
                                 usage=token_usage(reply.get("usage")),
                                 **{k: "trailer" for k in ("stream_timeout", "stream_interruption")
                                    if reply.get(k) == "trailer"},
                                 seconds=round(time.monotonic() - started, 4))
                break
            except CloudError as error:
                timeout = str(error) == "CONNECTION_TIMEOUT"
                received = isinstance(error, response_stream.ResponseError)
                details = error.diagnostics if received else {"phase": "open"}
                if trace:
                    trace.record("provider", attempt=attempt + 1, remaining=remaining, error=str(error),
                                 usage=token_usage(getattr(error, "usage", None)), **details,
                                 assembly_progress=state,
                                 skill_context=skill.context_stats,
                                 seconds=round(time.monotonic() - started, 4))
                if on_verified is not None and (timeout or received or str(error) == "CONNECTION_FAILED"):
                    # A consumed reply may be billed. Commit a failed turn instead
                    # of replaying the request or losing the original drawing.
                    outcome.failure = {
                        "CONNECTION_TIMEOUT": "模型请求超时，未自动重发。",
                        "INCOMPLETE_RESPONSE": "模型响应不完整，未执行中断批次的工具。",
                        "RESPONSE_TOO_LARGE": "模型响应超过限制，未执行该批次的工具。",
                    }.get(str(error), "模型连接中断或响应格式无效，未执行该批次的工具。")
                    outcome.failure_details = {"code": str(error), "provider_interruption": True, **details}
                    yield from outcome.finish(tools, "")
                    return
                if received or str(error) != "INCOMPLETE_RESPONSE" or attempt == 2:
                    raise
        if not remaining:
            break
        rounds = step
        try:
            message = reply["choices"][0]["message"]
            if (
                not isinstance(message, dict)
                or message.get("role") != "assistant"
                or not isinstance(message.get("content", "") or "", str)
            ):
                raise ValueError()
            calls = message.get("tool_calls") or []
            if not isinstance(calls, list) or len(calls) > response_stream.MAX_CALLS:
                raise ValueError()
            for call in calls:
                if (
                    not isinstance(call["id"], str)
                    or not isinstance(call["function"]["name"], str)
                    or not isinstance(call["function"]["arguments"], str)
                ):
                    raise TypeError()
        except (KeyError, TypeError, IndexError, ValueError):
            raise CloudError("INVALID_RESPONSE") from None
        yield {"model": reply.get("model") or client.model}
        if not calls:
            yield from outcome.finish(tools, message.get("content"))
            return
        messages.append(
            {
                k: message[k]
                for k in ("role", "content", "tool_calls", "reasoning_content")
                if k in message
            }
        )
        batch_ok = True
        for call in calls:
            name = call["function"]["name"]
            yield {"tool": json.dumps({"name": name, "state": "running"})}
            started = time.monotonic()
            arguments = call["function"]["arguments"]
            tools.run_error = None
            full_error = None
            try:
                arguments = json.loads(call["function"]["arguments"])
                if not isinstance(arguments, dict):
                    raise TypeError("Expected tool arguments")
                if name not in allowed:
                    if progress.paused and name in REFERENCES:
                        raise ValueError("References paused for this reply only. Inspect or work on the actual model.")
                    raise ValueError("Tool unavailable. Call read_skill with the applicable workflow first.")
                if name == "read_skill":
                    result = skill.read(arguments)
                    if result["workflow"] and (notice := budget.guidance(skill.selected)):
                        result["probe_budget"] = notice
                        if guide := progress.guidance(skill.selected):
                            key = "plate_guidance" if skill.selected == SINGLE else "assembly_guidance"
                            result[key] = guide
                else:
                    result = budget.execute(skill.selected, step, name, arguments)
                if (on_verified and name == "run_model" and result.get("ok")
                        and not result["component_only"]):
                    on_verified(result, tools.targets.get("placement_change"))
            except (
                OSError,
                ValueError,
                TypeError,
                SyntaxError,
                KeyError,
                subprocess.TimeoutExpired,
            ) as error:
                full_error = str(error)
                result = {"ok": False, "error": full_error[-2000:]}
            # Keep the compiled pages in turn history. Store just the page list
            # in the persistent transcript and task log, not a second copy of the SDK.
            if name == "run_model":
                path = arguments.get("path") if isinstance(arguments, dict) else None
                sketches.observe(path, result)
            failed = isinstance(result, dict) and result.get("ok") is False
            batch_ok = batch_ok and not failed
            feedback = result
            if (name == "run_model" and not failed and progress.active(skill.selected)
                    and not arguments.get("component_only") and result.get("ok")
                    and result.get("report", {}).get("step_valid")):
                feedback = dict(result, delivery_guidance=(
                    "Check remaining user requirements against measured coverage. "
                    "If satisfied, deliver now; do not add unsolicited previews or joints. "
                    "Keep required motion, verification and failure disclosures."
                ))
            if name == "read_skill" and not failed:
                result = dict(result, pages=list(result["pages"]))
            elif (name == "run_model" and failed and result.get("code") != EXHAUSTED and skill.selected
                  and (pages := skill.read({"pages": [REPAIR]})["pages"])):
                feedback = dict(result, skill_pages=pages)
                if trace:
                    trace.record("skill", reason="run_model", pages=list(pages))
            if trace:
                detail = full_error or tools.run_error
                trace.tool(call, arguments, dict(result, error=detail) if detail else result, started)
            args = arguments if isinstance(arguments, dict) else {}
            if progress.active(skill.selected) and name in allowed:
                progress.observe(step, name, args, result, tools)
            outcome.record(name, args, result)
            content = json.dumps(feedback, ensure_ascii=False)
            preview = content if result is feedback else json.dumps(result, ensure_ascii=False)
            yield {
                "tool": json.dumps(
                    {
                        "name": name,
                        "state": "failed" if failed else "completed",
                        "text": preview[:2000],
                    },
                    ensure_ascii=False,
                )
            }
            messages.append(
                {"role": "tool", "tool_call_id": call["id"], "content": content}
            )
        # Never stop between calls in the same reply. The normal finalizer
        # still verifies source identity, placement and the frozen STEP.
        if (
            on_verified is not None and remaining > 1 and batch_ok
            and skill.selected == ASSEMBLY and progress.active(skill.selected)
            and outcome.ended_with_whole and not outcome.failure
            and outcome._checked_delivery()
            and (summary := static_summary(tools.targets, outcome.last_good["report"]))
        ):
            yield from outcome.finish(tools, summary, automatic=True)
            return
    if balance and not (outcome.last_good or outcome.failure or outcome.wrote_notes):
        outcome.failure = "请求额度内未完成整机验证。"
    if progress.active(skill.selected) and not (outcome.last_good or outcome.failure or outcome.wrote_notes):
        # Keep the unmet drawing in this thread even if the model only read documents.
        outcome.failure = "尚未运行并验证整机。"
    yield from outcome.finish(tools, "", limit=True, rounds=rounds)
