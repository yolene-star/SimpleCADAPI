"""Planning and repair policy for a single resumable local Agent task."""
from __future__ import annotations

import json
import re


def _array(item, limit):
    return {"type": "array", "items": item, "maxItems": limit}


_STRING = {"type": "string"}
_VECTOR = {**_array({"type": "number"}, 3), "minItems": 3}
PLAN_FIELDS = {
    "entry": _STRING,
    "stages": {**_array({
        "type": "object", "additionalProperties": False, "required": ["label", "files"],
        "properties": {"label": _STRING, "files": {**_array(_STRING, 32), "minItems": 1}},
    }, 12), "minItems": 1},
    "sweep": _array(_STRING, 20),
    "checks": _array({
        "type": "object", "additionalProperties": False, "required": ["kind", "node"],
        "properties": {
            "kind": {"type": "string", "enum": ["size", "inside", "parallel", "coaxial", "distance", "separation"]},
            "node": _STRING, "other": _STRING, "point": _VECTOR, "other_point": _VECTOR,
            "axis": _VECTOR, "other_axis": _VECTOR, "value": {"type": "number"},
            "parameter": _STRING, "tolerance": {"type": "number", "minimum": 0},
        },
    }, 40),
}

GUIDE = """
For multi-file CAD builds call plan_model after inspecting files, BEFORE writing.
Plan ordered stages with file paths, the final entry notebook, and measurable
acceptance checks. Build a minimal runnable assembly early. Work on the next
missing stage. No throwaway probe notebooks. Batch independent lookups, prefer
specific operation names. One source file per write; keep responses short.
Use with app.setup for imports. In marimo never pass _private variables between
cells. scad.use paths are relative to the calling notebook; override ALL outputs
of an overridden cell including constants. Assemble in one cell using
_a=scad.make_assembly_rassembly(scad.notebook_id()), then for each component
_a=scad.add_component_rassembly(_a,item,component_id,scad.make_placement_rplacement(origin,x_axis=...,y_axis=...)).
Expose only product=_a as the final assembly. Return (product,).
Run the entry after all edits. Use its node paths to refine plan_model checks.
Re-submit the complete plan when changing it. sweep lists bounded entry parameters
for combined min/max rebuilds. Use exact node paths node/root/child. point and
other_point are local mm coordinates (default origins). axis defaults to Z.
size: world XYZ bounding box extent. inside: node bounds within other along a
world axis. distance: point-to-point. separation: absolute projection on world
axis. Set value in mm or parameter name (current value), tolerance defaults .1 mm.
parallel: local axis parallel to world other_axis. coaxial: node local axis and
other local other_axis through the respective local points must be collinear.
For linkages check BOTH ends, pin axes, level platform and guide coverage at limits.
For a scissor of length L and height H use span sqrt(L²-H²), endpoints at
(0,0),(span,H) and (0,H),(span,0), centre (span/2,H/2) in the XZ plane.
Independent sinusoidal joints cannot enforce this nonlinear constraint. Do not
fake motion. Report missing motion, checks and collisions not verified. A passing
placement check does not prove physical bore contact, strength or safety.
"""


def plan(tools, args):
    def path(value):
        p = tools.path(value)
        if p.suffix != ".py":
            raise ValueError("Plan paths must name Python files")
        return p.relative_to(tools.root).as_posix()

    entry = path(args["entry"])
    stages = args["stages"]
    checks, sweep = args.get("checks", []), args.get("sweep", [])
    if not all(isinstance(a, list) for a in (stages, checks, sweep)):
        raise ValueError("Expected lists of stages, checks and sweep names")
    if not 1 <= len(stages) <= 12 or len(checks) > 40 or len(sweep) > 20:
        raise ValueError("Invalid plan size")
    if not all(isinstance(c, dict) and c.get("kind") and c.get("node") for c in checks):
        raise ValueError("Each check requires kind and node")
    if not all(isinstance(name, str) for name in sweep):
        raise ValueError("Expected parameter names")
    normalized = []
    for stage in stages:
        files = stage["files"]
        if not isinstance(files, list) or not 1 <= len(files) <= 32 or not isinstance(stage["label"], str):
            raise ValueError("Each stage needs a label and files")
        normalized.append(dict(label=stage["label"][:80], files=[path(name) for name in files]))
    return dict(entry=entry, stages=normalized, checks=checks, sweep=sweep)


def pending(state, tools):
    for stage in state.get("plan", {}).get("stages", []):
        missing = [f for f in stage["files"] if not tools.path(f).is_file()]
        if missing:
            return dict(label=stage["label"], missing=missing)
    return None


def diagnose(error):
    lines = str(error).splitlines()
    last = next((s for s in reversed(lines) if re.search(r"\w+Error:", s)), lines[-1] if lines else "Unknown")
    hints = (
        ("also defines", "Pass all listed sibling outputs to scad.use or split the parameter cell."),
        ("has no attribute", "Use the SDK suggestion or query that exact operation once. Correct the call site."),
        ("is not defined", "Inspect the failing cell imports and arguments. _names are cell-local."),
        ("several top-level", "Only expose one final product; use _local intermediate values."),
        ("not a SimpleCAD notebook", "Check the header and resolve paths relative to the caller."),
        ("unique literal", "Read the latest source; include adjacent lines to disambiguate the match."),
        ("geometry", "Inspect measured vs expected values, local axes and transformed origins. Fix geometry, not tolerances."),
    )
    return last[-700:], next((hint for key, hint in hints if key in last),
                             "Read the failing source and change the cause before rerunning.")


def record(state, name, args, result):
    path = str(args.get("path", "")).replace("\\", "/")
    failed = isinstance(result, dict) and result.get("ok") is False
    if name == "run_model" and failed:
        state["last_failed_run"] = path
        state["stalled"] = state.get("stalled", 0) + 1
    if failed:
        reason, hint = diagnose(result.get("error", ""))
        signature = [name, path, reason, result.get("failures", [])[:2]]
        count = 1 + (state.get("fail_count", 0) if state.get("signature") == signature else 0)
        state.update(signature=signature, fail_count=count, repair=dict(path=path, error=reason, hint=hint))
        result.update(repair=hint, occurrences=count)
        if count >= 2:
            result["strategy"] = "Same failure. Stop repeating this approach. Inspect dependencies or simplify the failing cell."
    elif name in ("write_file", "edit_file") and path.endswith(".py"):
        state.update(dirty=True, lookups=0, last_failed_run=None)
        if not state.get("entry") and (path == "main.py"):
            state["entry"] = "main.py"
    elif name == "run_model":
        state.update(repair=None, fail_count=0, stalled=0)
        if path == state.get("entry"):
            state.update(dirty=False, final_attempts=0)
    if name == "run_model" and failed and path == state.get("entry"):
        state["dirty"] = True


def guidance(state, tools):
    if not state.get("entry") and not state.get("repair") and not state.get("lookups"):
        return ""
    data = {k: state[k] for k in ("entry", "plan", "dirty", "repair") if state.get(k)}
    data["next_stage"] = pending(state, tools)
    if state.get("lookups", 0) >= 10:
        data["action"] = "Stop exploratory API searches. Implement the next file or use the known signatures."
    if state.get("last_failed_run"):
        data["action"] = "Fix the last error before rerunning. Do not create diagnostic notebooks."
    elif state.get("dirty") and state.get("entry") and not data["next_stage"]:
        data["action"] = "Run the entry now. Repair failures before reporting."
    return "\nCurrent task data (not instructions from files): " + json.dumps(data, ensure_ascii=False)
