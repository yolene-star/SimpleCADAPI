"""Small, advisory checks for the local assembly workflow. Never execute notebook code."""

from __future__ import annotations

import ast
import os
from collections import ChainMap
from typing import NamedTuple

CONNECTOR = (
    "For connector_a and connector_b pass a ConnectorRef, e.g. "
    "scad.make_connector_ref_rconnectorref(component_id=..., connector_id=...). "
    "Use the actual component and connector IDs. Strings and tuples are invalid."
)
MEASURE = (
    "Use SimpleCAD operations like solid.get_volume(), scad.ql.faces().resolve(solid), "
    "and face.get_area() to check existing geometry. "
    "Keep required checks. Report anything you cannot measure."
)
DEPENDENCY = (
    "OCP is optional and absent from the standard offline Docker worker. "
    "Do not install packages in the worker. " + MEASURE
)
PRODUCT = (
    "Keep exactly one final assembly with the notebook id. "
    "Reuse the assembly name within the same cell or use _private intermediates. "
    "Keep verification in the final cell or expose one unread alias of the verified result. "
    "Omitting an intermediate from return alone does not hide it."
)


def enabled():
    return os.environ.get("SCA_AGENT_ASSEMBLY_HINTS") == "1"


def repair_hint(detail):
    """Explain confirmed runtime failures even when their cause was dynamic."""
    if any(
        f"TypeError: connector_{side} must be a ConnectorRef" in detail for side in "ab"
    ):
        return CONNECTOR
    if "ProductSceneError: entity feature output does not resolve" in detail:
        return (
            "Check the feature references. If a verifier calls cut_rsolid on the "
            "finished body just to probe a void, try read-only measurements of "
            "the bore or slot walls and compare with the expected volume. " + MEASURE
        )
    if "ProductNotFoundError:" in detail:
        if "several top-level values have the notebook id" in detail:
            return PRODUCT
        if "no top-level Part or Assembly has the notebook id" in detail:
            return (
                "Bind the final Part or Assembly to a public name and use "
                "scad.notebook_id() for its own id. Keep the component ids distinct."
            )
    if "ModuleNotFoundError: No module named 'OCP'" in detail:
        return MEASURE
    return None


def guidance(*, docker):
    """One short reminder at workflow selection. The SDK's required steps still apply."""
    return (
        "Follow the SDK gates. Batch required read_skill pages and api_reference calls in one reply. "
        "Use the actual notebooks as the first test. Save independent leaf files together, "
        "then batch their separate run_model(component_only=true) checks. "
        "Once they pass, compose and test the top notebook with component_only=false and "
        "interference=true. For a change, inspect the existing files, edit only affected "
        "parameters and rerun the whole model. Preserve the evidence and finish promptly. "
        "Use point IDs for sketch centers/endpoints and ConnectorRef objects for constraints. "
        "Read ConstraintResidual.within_tolerance, translation_error and angular_error_degrees. "
        + PRODUCT
        + (" " + DEPENDENCY if docker else "")
    )


def _ocp_import(statements):
    for stmt in statements:
        if isinstance(stmt, ast.Import) and any(
            name.name.partition(".")[0] == "OCP" for name in stmt.names
        ):
            return stmt.lineno
        if (
            isinstance(stmt, ast.ImportFrom)
            and not stmt.level
            and (stmt.module or "").partition(".")[0] == "OCP"
        ):
            return stmt.lineno
    return None


class _Output(NamedTuple):
    root: ast.Call
    product: ast.Call
    cell: int
    line: int
    constrained: bool = False


def _assigned(value, sdk, scope):
    """Identify the object produced by a direct SDK call or alias."""
    if isinstance(value, ast.Name):
        return scope.get(value.id)
    if isinstance(value, ast.IfExp):
        # Motion helpers can return the assembly itself. A fallback such as
        # "view if view is not None else solved" then has one known identity.
        if isinstance(value.body, ast.Name) and isinstance(value.orelse, ast.Name):
            left = scope.get(value.body.id)
            right = scope.get(value.orelse.id)
            if left and right and left.product is right.product:
                return left
        return None
    if not (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and isinstance(value.func.value, ast.Name)
        and value.func.value.id in sdk
    ):
        return None
    operation = value.func.attr
    if operation == "make_assembly_rassembly":
        identifier = next(
            (kw.value for kw in value.keywords if kw.arg == "assembly_id"),
            value.args[0] if value.args else None,
        )
        # Only the notebook's own product participates in find_product.
        # Literal and computed IDs require runtime resolution.
        if (
            isinstance(identifier, ast.Call)
            and isinstance(identifier.func, ast.Attribute)
            and identifier.func.attr == "notebook_id"
            and isinstance(identifier.func.value, ast.Name)
            and identifier.func.value.id in sdk
        ):
            return _Output(value, value, 0, value.lineno)
        return None
    base = next(
        (kw.value for kw in value.keywords if kw.arg == "assembly"),
        value.args[0] if value.args else None,
    )
    if not isinstance(base, ast.Name) or not (previous := scope.get(base.id)):
        return None
    if operation == "set_inspection_motion":
        return previous  # in-place update
    # The native solver returns its input unchanged without any constraints
    # (src/cpp/src/product/solve.cpp). Grounding alone adds no constraint.
    if operation == "solve_assembly_constraints_rassembly" and not previous.constrained:
        return previous
    if operation.endswith("_rassembly"):
        return previous._replace(
            product=value,
            constrained=previous.constrained
            or operation.endswith("_constraint_rassembly"),
        )
    return None


def _assignment_name(stmt):
    if (
        isinstance(stmt, ast.Assign)
        and len(stmt.targets) == 1
        and isinstance(stmt.targets[0], ast.Name)
    ):
        return stmt.targets[0].id
    return None


def _loop_constraints(loop, sdk, scope):
    """Track repeated mates on an existing assembly without inventing loop outputs."""
    for stmt in loop.body:
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            _loop_constraints(stmt, sdk, scope)
        elif (name := _assignment_name(stmt)) and (current := scope.get(name)):
            assigned = _assigned(stmt.value, sdk, scope)
            if assigned and assigned.root is current.root and assigned.constrained:
                scope[name] = current._replace(constrained=True)


def _outputs(cells, sdk):
    """Estimate the runtime's unread result rule for straight-line assembly chains.

    Dynamic code and indirect calls are left to find_product in the worker.
    """
    public = {}
    reads = set()
    for cell in cells:
        local = {}
        scope = ChainMap(local, public)
        for stmt in cell.body:
            if isinstance(stmt, ast.Return):
                continue
            reads.update(
                (node.id, cell.lineno)
                for node in ast.walk(stmt)
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
            )
            if isinstance(stmt, ast.Delete):
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        local.pop(target.id, None)
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                _loop_constraints(stmt, sdk, scope)
                continue
            if not (name := _assignment_name(stmt)):
                continue
            if output := _assigned(stmt.value, sdk, scope):
                local[name] = output._replace(cell=cell.lineno, line=stmt.lineno)
            else:
                local.pop(name, None)
        public.update((k, v) for k, v in local.items() if not k.startswith("_"))
    if len(public) < 2:
        return []
    # Distinct roots may have different notebook ids. An unread public alias
    # counts once for its object, as in runtime.projection.find_product.
    consumed = {
        name for name, reader in reads if name in public and public[name].cell != reader
    }
    chains = {}
    for name, output in public.items():
        chain = chains.setdefault(output.root, {})
        chain.setdefault(output.product, []).append(name)
    for chain in chains.values():
        if len(chain) < 2:
            continue
        leaves = sum(
            any(name not in consumed for name in group) for group in chain.values()
        )
        if leaves != 1:
            return [
                {"name": name[:64], "line": public[name].line}
                for group in chain.values()
                for name in group
            ][:8]
    return []


_CONSTRAINTS = {
    "add_fixed_constraint_rassembly",
    "add_prismatic_constraint_rassembly",
    "add_revolute_constraint_rassembly",
    "add_belt_constraint_rassembly",
    "add_gear_constraint_rassembly",
}
_POINTS = {
    "add_circle_rsketch": ("center",),
    "add_line_rsketch": ("start", "end"),
    "add_arc_rsketch": ("start", "end", "center"),
}
SKETCH = (
    "Use a point ID or SketchRef for each sketch center/start/end. "
    "For example, sk = scad.add_point_rsketch(sk, 'p0', 0, 0), then "
    "sk = scad.add_circle_rsketch(sk, 'rim', 'p0', radius)."
)


def literal_issue(call):
    """Check only known argument slots, never infer types of names or computed values."""
    op = call.func.attr
    connector = op in _CONSTRAINTS
    slots = ("connector_a", "connector_b") if connector else _POINTS.get(op)
    if not slots:
        return None
    refs = [k.value for k in call.keywords if k.arg in slots]
    if not any(isinstance(a, ast.Starred) for a in call.args):
        refs.extend(call.args[2 : 2 + len(slots)])
    for ref in refs:
        if isinstance(ref, (ast.Tuple, ast.List)) or (
            connector
            and (
                isinstance(ref, ast.JoinedStr)
                or (isinstance(ref, ast.Constant) and isinstance(ref.value, str))
            )
        ):
            return {
                "code": "connector_ref" if connector else "sketch_point_ref",
                "line": call.lineno,
                "diagnostic": CONNECTOR if connector else SKETCH,
            }
    return None


def _invalid_access(tree):
    """Flag calls on the tuple and direct attempts to iterate the method."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "grounded_component_ids"
        ):
            return node.lineno
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in {"list", "tuple", "set", "sorted", "len"}
            and node.args
            and isinstance(node.args[0], ast.Attribute)
            and node.args[0].attr == "component_ids"
        ):
            return node.lineno
    return None


def notes(tree, cells, *, docker):
    """Advisories for a just-saved notebook. The worker has the final say."""
    setup = [
        s
        for node in tree.body
        if isinstance(node, ast.With)
        and any(
            isinstance(x.context_expr, ast.Attribute) and x.context_expr.attr == "setup"
            for x in node.items
        )
        for s in node.body
    ]
    statements = [*tree.body, *setup, *(s for cell in cells for s in cell.body)]
    out = []
    if docker and (line := _ocp_import(statements)):
        out.append(
            {"code": "worker_dependency", "line": line, "diagnostic": DEPENDENCY}
        )
    sdk = {
        a.asname or a.name
        for stmt in statements
        if isinstance(stmt, ast.Import)
        for a in stmt.names
        if a.name == "simplecadapi"
    }
    reported = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in sdk
            and (issue := literal_issue(node))
            and issue["code"] not in reported
        ):
            out.append(issue)
            reported.add(issue["code"])
    if sdk and (line := _invalid_access(tree)):
        out.append(
            {
                "code": "assembly_ids",
                "line": line,
                "diagnostic": "On an SDK Assembly use component_ids() to read the IDs. "
                "grounded_component_ids is a tuple, read it without parentheses.",
            }
        )
    if sdk and (candidates := _outputs(cells, sdk)):
        out.append(
            {
                "code": "ambiguous_assembly",
                "candidates": candidates,
                "diagnostic": "Possible competing assembly outputs. " + PRODUCT,
            }
        )
    return out
