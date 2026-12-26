"""Machine-readable Agent commands for the live editor's design history."""

from pathlib import Path
from urllib.parse import quote

from ..editor.cli import _call, _find_editor, _pin_options, _pinned, _print_json


def configure(subparsers):
    def bind(parser, route):
        parser.add_argument("--workspace", type=Path, default=Path.cwd())
        _pin_options(parser)
        parser.set_defaults(handler=_execute, printer=_print_json, route=route)
        return parser

    evidence = subparsers.add_parser(
        "evidence", help="List or export sanitized local Agent task logs"
    )
    evidence.add_argument("--workspace", type=Path, default=Path.cwd())
    evidence.add_argument("--task")
    evidence.add_argument("--out", type=Path)
    evidence.add_argument(
        "--delivery", type=Path, help="Execute and match a trusted delivery ZIP"
    )
    evidence.set_defaults(handler=_evidence, printer=_print_json)
    history = bind(
        subparsers.add_parser("history", help="List the editor's design history"),
        "history",
    )
    show = bind(history.add_subparsers().add_parser("show"), "history/show")
    show.add_argument("id")
    version = subparsers.add_parser(
        "version", help="Save, annotate, restore or compare CAD models"
    ).add_subparsers(required=True)
    deliver = version.add_parser(
        "deliver", help="Rebuild a trusted saved revision into a new ZIP"
    )
    deliver.add_argument("id")
    deliver.add_argument("--workspace", type=Path, default=Path.cwd())
    deliver.add_argument(
        "--notebook", required=True, help="Workspace-relative entry path"
    )
    deliver.add_argument("--out", type=Path, required=True)
    verify = version.add_parser(
        "verify", help="Execute trusted ZIP sources and compare the supplied STEP"
    )
    verify.add_argument("archive", type=Path)
    for command in (deliver, verify):
        command.set_defaults(handler=_delivery, printer=_print_json)
    save = bind(version.add_parser("save"), "history/save")
    save.add_argument("--name", required=True)
    restore = bind(version.add_parser("restore"), "history/restore")
    restore.add_argument("id")
    compare = bind(version.add_parser("compare"), "history/compare")
    compare.add_argument("left")
    compare.add_argument("right")
    check = bind(version.add_parser("check"), "inspection/check")
    check.add_argument("id")
    note = bind(version.add_parser("annotate"), "history/annotate")
    note.add_argument("id")
    note.add_argument("--summary", required=True)
    for field in ("request", "message", "session"):
        note.add_argument("--" + field)
    branch = subparsers.add_parser(
        "branch", help="Manage design branches"
    ).add_subparsers(required=True)
    bind(branch.add_parser("list"), "branches")
    create = bind(branch.add_parser("create"), "branches/create")
    create.add_argument("--name", required=True)
    create.add_argument("--id", help="Base revision (default: current)")
    switch = bind(branch.add_parser("switch"), "branches/switch")
    switch.add_argument("name")
    for command in (restore, create, switch):
        command.add_argument(
            "--confirm-files",
            action="store_true",
            help="Also restore listed dependencies",
        )


def _execute(args):
    found = _find_editor(args.workspace, _pinned(args))
    if not found:
        raise ValueError("Open this workspace with sca edit first")
    root, url, instance = found
    route = args.route
    body = None
    if route == "history/show":
        route = "history/" + quote(args.id, safe="")
    elif route not in ("history", "branches"):
        current = _call(url, "/api/history")
        if "error" in current:
            return current, 1
        body = {
            "expected": current["current"],
            "expectedBranch": current["branch"],
            "notebook": current["notebook"],
        }
        for key in (
            "id",
            "name",
            "summary",
            "request",
            "message",
            "session",
            "left",
            "right",
        ):
            if getattr(args, key, None) is not None:
                body[key] = getattr(args, key)
        if route == "history/annotate":
            body["source"] = "agent"
        if route == "branches/create":
            route = "branches"
        if getattr(args, "confirm_files", False):
            body["confirm"] = True
    report = _call(url, "/api/" + route, body, timeout=620)
    report["editor"] = {"instance": instance, "workspace": str(root), "url": url}
    return report, 1 if "error" in report or report.get("confirmFiles") else 0


def _delivery(args):
    from .delivery import export, verify
    from .store import Store

    if hasattr(args, "archive"):
        return verify(args.archive), 0
    store = Store(args.workspace, Path(args.notebook).as_posix())
    return export(store, args.id, args.out), 0


def _evidence(args):
    from ..editor.task_trace import directory, export, read

    if args.task and args.out:
        return export(args.workspace, args.task, args.out, args.delivery), 0
    if args.task or args.out or args.delivery:
        raise ValueError("Export requires --task and --out")
    tasks = []
    for path in directory(args.workspace).glob("*.jsonl"):
        events = read(args.workspace, path.stem)
        start = events[0]
        tasks.append(
            {k: start[k] for k in ("task", "thread", "message", "utc", "model")}
            | {"status": events[-1].get("status", "interrupted")}
        )
    return {"tasks": sorted(tasks, key=lambda row: row["utc"], reverse=True)}, 0
