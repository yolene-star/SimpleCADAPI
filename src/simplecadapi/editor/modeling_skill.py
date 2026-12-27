"""Bind the SDK's compiled SimpleCAD skill to a single modeling conversation turn."""

from __future__ import annotations

from functools import lru_cache
from pathlib import PurePosixPath

from ..skill import SkillBuildError, collect_source_files, compile_text
from ..skill.lint import ALWAYS_READ, workflow_batches
from ..skill.runtime import bundled_project
from .physpace import CloudError

TARGET = "localagent"
INITIAL = ("SKILL.md", *ALWAYS_READ)
REPAIR = "references/discipline/failure-and-repair.md"
MAX_PAGES = 8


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
        self._sent = set(INITIAL)

    def instructions(self):
        return "\n\n".join(
            [
                "Mode: unattended. Follow the bundled SimpleCAD skill and its local Agent host bindings.",
                *(f"--- {path} ---\n{self._pages[path]}" for path in INITIAL),
            ]
        )

    def read(self, arguments):
        """Expand a route's complete Read now row or batch its Read when pages."""
        if not arguments or arguments.keys() - {"workflow", "pages"}:
            raise ValueError("Supply workflow or pages to read_skill")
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

        requested = list(self.routes.get(workflow, ()))
        for path in paths:
            name = (
                path
                if path.startswith("references/") or path == "SKILL.md"
                else "references/" + path
            )
            if name not in self._pages:
                raise ValueError(
                    "Unknown skill page. Use a path from the skill's Read when table."
                )
            # Assembly instructions link directly to the single-part workflow.
            # Following that link must also load its requirement template and gates.
            if name in self._batches:
                requested.extend(self._batches[name])
                workflow = workflow or PurePosixPath(name).stem
            else:
                requested.append(name)
        # Validate the entire batch before changing tool availability or deduplicating.
        new = {name: self._pages[name] for name in requested if name not in self._sent}
        already = [name for name in dict.fromkeys(requested) if name in self._sent]
        self._sent.update(new)
        if workflow and self.selected is None:
            self.selected = workflow
        return {"workflow": workflow, "pages": new, "already_read": already}
