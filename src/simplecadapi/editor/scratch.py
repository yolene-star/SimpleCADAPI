"""Track disposable notebooks separately from required project edits for one turn."""


class Scratch:
    """Use workspace-relative paths from the file tools and actual worker dependencies."""

    def __init__(self):
        self._candidates: set[str] = set()
        self._temporary: set[str] = set()

    def wrote(self, name: str, created: bool):
        if created and name.endswith(".py"):
            if name.startswith("scratch/"):
                self._temporary.add(name)
            elif name == "probe.py":
                self._candidates.add(name)
        # A root probe is only an implicit trial at the revision tested as a
        # component. It could be rewritten into a deliverable later this turn.
        if name in self._candidates:
            self._temporary.discard(name)

    def run(self, name: str, component: bool):
        """Record a successful run. A whole-model entry is never a trial."""
        if not component:
            self._candidates.discard(name)
            self._temporary.discard(name)
        elif name in self._candidates:
            self._temporary.add(name)

    def tested_probe(self):
        return "probe.py" in self._temporary

    def unused(self, sources) -> set[str]:
        """Once used by a whole model, a source stays required for this turn."""
        required = set(sources)
        self._candidates.difference_update(required)
        self._temporary.difference_update(required)
        return self._temporary.copy()
