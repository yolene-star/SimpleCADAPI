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


def _cells(tree):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    if any(kw.arg == "disabled" for kw in dec.keywords):
                        continue
                    dec = dec.func
                if isinstance(dec, ast.Attribute) and dec.attr == "cell":
                    yield node
                    break


def _definitions(tree):
    for cell in _cells(tree):
        for stmt in cell.body:
            if isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and not target.id.startswith("_"):
                        yield cell, target


def _calls(cell):
    # Do not assume optional branches or helper bodies execute.
    for stmt in cell.body:
        if isinstance(
            stmt, (ast.Expr, ast.Assign, ast.AnnAssign, ast.Return)
        ) and isinstance(stmt.value, ast.Call):
            yield stmt, stmt.value


def diagnose(root: Path, entry: Path):
    """Return the first certain fault, deferring dynamic code to the worker."""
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
        if "[tool.simplecadapi]" in source:
            header = source.split("# /// script", 1)[-1].split("# ///", 1)[0]
            match = re.search(r"(?m)^#\s*revision\s*=\s*\d", header)
            if match:
                return error(
                    "revision_invalid",
                    source[: source.index(header) + match.start()].count("\n") + 1,
                    'Use a TOML string in the script header, e.g. # revision = "r1".',
                )
        if not any(
            isinstance(n, ast.Import)
            and any(a.name == "marimo" for a in n.names)
            or isinstance(n, ast.ImportFrom)
            and n.module == "marimo"
            for n in tree.body
        ):
            return error(
                "not_notebook",
                1,
                "Create a marimo notebook with import marimo, app = marimo.App() and @app.cell.",
            )
        names = visited[path]
        for cell, target in _definitions(tree):
            earlier = names.setdefault(target.id, cell)
            if earlier is not cell:
                return error(
                    "duplicate_definition",
                    target.lineno,
                    f"{target.id} was defined in another cell (line {earlier.lineno}). Keep one public definition or use a local _name.",
                )
        aliases = {
            a.asname or a.name
            for n in ast.walk(tree)
            if isinstance(n, ast.Import)
            for a in n.names
            if a.name == "simplecadapi"
        }
        for cell in _cells(tree):
            for stmt, call in _calls(cell):
                fn = call.func
                if not (
                    isinstance(fn, ast.Attribute)
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id in aliases
                ):
                    continue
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
