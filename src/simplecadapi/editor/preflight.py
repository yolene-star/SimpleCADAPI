"""Fast diagnostics for literal notebook operations. Never import the user's code."""

import ast
import re
from pathlib import Path

_NEW_ASSEMBLY = {
    "add_component_rassembly",
    "ground_component_rassembly",
    "add_linear_pattern",
    "add_circular_pattern",
    "mate_component",
    "move_components",
}

_MAX_CONFLICTS = 12
_HINT = (
    "Keep one public definition per name. Use _local names (including import "
    "aliases) inside a cell, or return the shared value and pass it to other cells."
)


def _cells(tree):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    if any(
                        kw.arg == "disabled"
                        and not (
                            isinstance(kw.value, ast.Constant)
                            and kw.value.value is False
                        )
                        for kw in dec.keywords
                    ):
                        continue
                    dec = dec.func
                if isinstance(dec, ast.Attribute) and dec.attr == "cell":
                    yield node
                    break


def _public_targets(target):
    if isinstance(target, ast.Name):
        if not target.id.startswith("_"):
            yield target.id, target
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from _public_targets(item)
    elif isinstance(target, ast.Starred):
        yield from _public_targets(target.value)


def _bindings(cell):
    # Skip conditional branches, object mutations and bare annotations.
    for stmt in cell.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                yield from _public_targets(target)
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
            yield from _public_targets(stmt.target)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                # "import x.y" binds x. An explicit alias replaces that binding.
                name = alias.asname or alias.name.partition(".")[0]
                if name != "*" and not name.startswith("_"):
                    yield name, alias
        elif isinstance(
            stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ) and not stmt.name.startswith("_"):
            yield stmt.name, stmt


def _definitions(tree):
    """Find public conflicts, returning only assignments as possible CAD overrides."""
    assignments = {}
    names = {}
    conflicts = []
    more = 0
    for cell in _cells(tree):
        seen = set()
        for name, target in _bindings(cell):
            if isinstance(target, ast.Name):
                assignments.setdefault(name, target.lineno)
            if name in seen:
                continue
            seen.add(name)
            if name not in names:
                names[name] = target.lineno
            elif len(conflicts) < _MAX_CONFLICTS:
                conflicts.append(
                    {
                        "name": name[:64],
                        "first_line": names[name],
                        "line": target.lineno,
                    }
                )
            else:
                more += 1
    if not conflicts:
        return assignments, None
    return assignments, {
        "code": "duplicate_definition",
        "conflicts": conflicts,
        "more": more,
        "diagnostic": _HINT,
    }


def _is_notebook(tree):
    return any(
        isinstance(n, ast.Import)
        and any(a.name == "marimo" for a in n.names)
        or isinstance(n, ast.ImportFrom)
        and n.module == "marimo"
        for n in tree.body
    )


def write_diagnostics(source):
    """Return the existing duplicate-definition check without optional advisories."""
    return write_feedback(source).get("preflight")


def _revision_issue(source):
    if "[tool.simplecadapi]" not in source:
        return None
    header = source.split("# /// script", 1)[-1].split("# ///", 1)[0]
    match = re.search(r"(?m)^#\s*revision\s*=\s*\d", header)
    if not match:
        return None
    return {
        "code": "revision_invalid",
        "line": source[: source.index(header) + match.start()].count("\n") + 1,
        "diagnostic": 'Use a TOML string in the script header, e.g. # revision = "r1".',
    }


def write_feedback(source, *, assembly=False, docker=False):
    """Check one just-compiled file without resolving imports or unfinished dependencies."""
    if "cell" not in source or "marimo" not in source:
        return {}
    tree = ast.parse(source)
    if not _is_notebook(tree):
        return {}
    result = {}
    if issue := _definitions(tree)[1]:
        result["preflight"] = issue
    advice = []
    if assembly and (issue := _revision_issue(source)):
        advice.append(issue)
    if assembly and (
        "make_assembly_rassembly" in source
        or "_constraint_rassembly" in source
        or "_rsketch" in source
        or (docker and "OCP" in source)
    ):
        from .assembly_guidance import notes

        advice.extend(notes(tree, list(_cells(tree)), docker=docker))
    if advice:
        result["modeling_notes"] = advice
    return result


def _calls(cell):
    # Do not assume optional branches or helper bodies execute.
    for stmt in cell.body:
        if isinstance(
            stmt, (ast.Expr, ast.Assign, ast.AnnAssign, ast.Return)
        ) and isinstance(stmt.value, ast.Call):
            yield stmt, stmt.value


def _setup_sdk(tree):
    """A guarded call must use an unshadowed SDK alias from the notebook setup."""
    aliases = {
        a.asname or a.name
        for block in tree.body
        if isinstance(block, ast.With)
        and any(
            isinstance(x.context_expr, ast.Attribute) and x.context_expr.attr == "setup"
            for x in block.items
        )
        for stmt in block.body
        if isinstance(stmt, ast.Import)
        for a in stmt.names
        if a.name == "simplecadapi"
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            aliases.discard(node.id)
        elif isinstance(node, ast.arg):
            aliases.discard(node.arg)
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and isinstance(node.value, ast.Name)
        ):
            aliases.discard(node.value.id)
        elif isinstance(node, ast.alias) and node.name != "simplecadapi":
            aliases.discard(node.asname or node.name.split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            aliases.discard(node.name)
    return aliases


def diagnose(root: Path, entry: Path):
    """Return the first certain fault, deferring dynamic code to the worker."""
    from . import assembly_guidance

    guarded = assembly_guidance.enabled()
    visited = {}

    def inspect(path, depth=0):
        if depth > 32 or len(visited) >= 256:
            return None
        if path in visited:
            return None
        visited[path] = {}
        relative = path.relative_to(root).as_posix()

        def error(code, line, hint):
            return {
                "ok": False,
                "code": code,
                "line": line,
                "path": relative,
                "diagnostic": hint,
                "error": f"{relative}:{line}: {hint}",
            }

        try:
            if path.stat().st_size > 120000:
                return None
            source = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source)
        except SyntaxError as exc:
            return error("syntax", exc.lineno or 1, exc.msg)
        except (UnicodeError, OSError):
            return None
        if issue := _revision_issue(source):
            return error(issue["code"], issue["line"], issue["diagnostic"])
        if not _is_notebook(tree):
            return error(
                "not_notebook",
                1,
                "Create a marimo notebook with import marimo, app = marimo.App() and @app.cell.",
            )
        visited[path], issue = _definitions(tree)
        if issue:
            first = issue["conflicts"][0]
            hint = (
                f"{first['name']} was defined in another cell (line {first['first_line']}). "
                + issue["diagnostic"]
            )
            return {**issue, **error(issue["code"], first["line"], hint)}
        aliases = {
            a.asname or a.name
            for n in ast.walk(tree)
            if isinstance(n, ast.Import)
            for a in n.names
            if a.name == "simplecadapi"
        }
        trusted = _setup_sdk(tree) if guarded else set()
        for cell in _cells(tree):
            for stmt, call in _calls(cell):
                fn = call.func
                if not (
                    isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id in aliases
                ):
                    continue
                if fn.value.id in trusted and (
                    issue := assembly_guidance.literal_issue(call)
                ):
                    return error(issue["code"], issue["line"], issue["diagnostic"])
                if fn.attr in _NEW_ASSEMBLY and isinstance(stmt, ast.Expr):
                    return error(
                        "discarded_return",
                        call.lineno,
                        f"{fn.attr} returns a new Assembly. Assign the result back to your assembly variable.",
                    )
                if (
                    fn.attr != "use"
                    or not call.args
                    or not isinstance(call.args[0], ast.Constant)
                ):
                    continue
                raw = call.args[0].value
                if not isinstance(raw, str) or not raw.endswith(".py"):
                    continue
                dep = (path.parent / raw).resolve()
                if (
                    not dep.is_relative_to(root)
                    or any(p.startswith(".") for p in dep.relative_to(root).parts)
                    or not dep.is_file()
                ):
                    return error(
                        "missing_reference",
                        call.lineno,
                        f"Check {raw!r}. scad.use resolves from {relative}, within the project.",
                    )
                issue = inspect(dep, depth + 1)
                if issue:
                    return issue
                symbols = visited.get(dep, {})
                for kw in call.keywords:
                    if not kw.arg or kw.arg == "id" or kw.arg in symbols:
                        continue
                    similar = [k for k in symbols if k.casefold() == kw.arg.casefold()]
                    if len(similar) == 1:
                        return error(
                            "override_case",
                            kw.lineno,
                            f"Check {kw.arg!r} in {raw!r}. Override names are case-sensitive. Use {similar[0]!r}.",
                        )
        return None

    return inspect(entry)
