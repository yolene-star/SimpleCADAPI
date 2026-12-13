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

    history = bind(
        subparsers.add_parser("history", help="List the editor's design history"),
        "history",
    )
    show = bind(history.add_subparsers().add_parser("show"), "history/show")
    show.add_argument("id")
    version = subparsers.add_parser(
        "version", help="Save, annotate, restore or compare CAD models"
    ).add_subparsers(required=True)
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
