"""Bind the SDK's compiled SimpleCAD skill to a single modeling conversation turn."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import PurePosixPath

from ..skill import SkillBuildError, collect_source_files, compile_text
from ..skill.lint import ALWAYS_READ, workflow_batches
from ..skill.runtime import bundled_project
from .physpace import CloudError
from .skill_context import REOPEN, fold_pages

TARGET = "localagent"
INITIAL = ("SKILL.md", *ALWAYS_READ)
REPAIR = "references/discipline/failure-and-repair.md"
MAX_PAGES = 8


def _missing_page(pages, name, index):
    """Suggest only compiled paths. Never echo arbitrary paths or inspect the workspace."""
    if (
        len(name) > 200
        or ".." in name
        or not re.fullmatch(r"references/[\w./-]+", name)
    ):
        return f"item {index} (invalid SDK path)"
    filename = name.rsplit("/", 1)[-1]
    symbol = filename.removesuffix(".md")
    matches = [
        p for p in pages if p.rsplit("/", 1)[-1].casefold() == filename.casefold()
    ]
    if not matches and re.fullmatch(r"\w{3,64}", symbol):
        prefix = f"references/docs/api/make_{symbol.casefold()}_"
        matches = [p for p in pages if p.startswith(prefix)]
    hint = (
        ", ".join(sorted(matches)[:2]) or "check api_reference or the Read when table"
    )
    return f"item {index} ({filename[:80]}) → {hint}"


@lru_cache(maxsize=1)
def _compiled_skill():
    """Compile installed resources once. Tool input never becomes a filesystem path."""
    project = bundled_project()
    if TARGET not in project.targets:
        raise SkillBuildError("Missing localagent skill target")
    pages = {}
    for entry in collect_source_files(
        project.source, frozenset(project.targets), project.root
    ):
        name = entry.relative.as_posix()
        if name != "SKILL.md" and not (
            name.startswith("references/") and name.endswith(".md")
        ):
            continue
        if entry.text is None or entry.path.is_symlink():
            continue
        pages[name] = compile_text(entry.text, TARGET, entry.blocks or [])

    batches = workflow_batches(pages.get("SKILL.md", ""))
    required = set(INITIAL).union({REPAIR}, *batches.values())
    if (
        not batches
        or any(path not in batch for path, batch in batches.items())
        or any(not pages.get(name) for name in required)
    ):
        raise SkillBuildError("Incomplete SimpleCAD skill")
    return pages, batches


class ModelingSkill:
    def __init__(self):
        try:
            self._pages, self._batches = _compiled_skill()
        except (OSError, SkillBuildError) as exc:
            raise CloudError("MODELING_SKILL_UNAVAILABLE") from exc
        self.routes = {
            PurePosixPath(path).stem: required
            for path, required in self._batches.items()
        }
        self.selected = None
        self._loaded_workflows = set()
        self._sent = set(INITIAL)
        self._archived = set()
        self.context_stats = {"folded_pages": 0, "saved_chars": 0}

    def compact(self, outgoing, reads, current_round):
        """Record which previously supplied pages need a fresh copy on request."""
        pinned = {REPAIR, *self.routes.get(self.selected, ())}
        self._archived, saved = fold_pages(outgoing, reads, current_round, pinned)
        self.context_stats = {"folded_pages": len(self._archived), "saved_chars": saved}

    def instructions(self):
        return "\n\n".join(
            [
                "Mode: unattended. Follow the bundled SimpleCAD skill and its local Agent host bindings.",
                *(f"--- {path} ---\n{self._pages[path]}" for path in INITIAL),
            ]
        )

    def read(self, arguments):
        """Expand a route's complete Read now row or batch its Read when pages."""
        if not arguments.keys() & {"workflow", "pages"} or arguments.keys() - {
            "workflow",
            "pages",
            "full",
        }:
            raise ValueError("Supply workflow or pages to read_skill")
        full = arguments.get("full", False)
        if not isinstance(full, bool):
            raise TypeError("full must be a boolean")
        workflow = arguments.get("workflow")
        paths = arguments.get("pages", [])
        if "workflow" in arguments and (
            not isinstance(workflow, str) or workflow not in self.routes
        ):
            raise ValueError("Choose a workflow from " + ", ".join(self.routes))
        if "pages" in arguments and (
            not isinstance(paths, list)
            or not 1 <= len(paths) <= MAX_PAGES
            or not all(isinstance(p, str) and p for p in paths)
        ):
            raise ValueError(f"Supply 1-{MAX_PAGES} skill page names")

        workflows = {workflow} if workflow else set()
        requested = list(self.routes.get(workflow, ()))
        missing = []
        for index, path in enumerate(paths, 1):
            name = (
                path
                if path.startswith("references/") or path == "SKILL.md"
                else "references/" + path
            )
            if name not in self._pages:
                missing.append(_missing_page(self._pages, name, index))
                continue
            # Assembly instructions link directly to the single-part workflow.
            # Following that link must also load its requirement template and gates.
            if name in self._batches:
                requested.extend(self._batches[name])
                nested = PurePosixPath(name).stem
                workflows.add(nested)
                workflow = workflow or nested
            else:
                requested.append(name)
        # Validate the entire batch before changing tool availability or deduplicating.
        if missing:
            raise ValueError(
                "Unknown skill page. No pages loaded. " + " | ".join(missing)
            )
        # A newly selected workflow must see its complete required batch even
        # if one of its pages was previously read as optional and then folded.
        required = {
            path
            for route in workflows - self._loaded_workflows
            for path in self.routes[route]
        }
        visible = self._sent - self._archived
        new, already, summarized = {}, [], []
        for name in dict.fromkeys(requested):
            if name in visible:
                already.append(name)
            elif name in self._archived and not full and name not in required:
                summarized.append(name)
            else:
                new[name] = self._pages[name]
        self._archived.difference_update(new)
        self._sent.update(new)
        self._loaded_workflows.update(workflows)
        if workflow and self.selected is None:
            self.selected = workflow
        result = {"workflow": workflow, "pages": new, "already_read": already}
        if summarized:
            result.update(summarized=summarized, reopen=REOPEN)
        return result
