"""Reserve modeling requests for real parts, assembly checks and repairs."""

EXHAUSTED = "PROBE_BUDGET_EXHAUSTED"
MAX_PROBE_ROUNDS = 6
RESERVED_ROUNDS = 12
SINGLE = "single-part-modeling"
ASSEMBLY = "assembly-product-build"
_NEXT = "Work on the actual parts and run the top assembly. Formal component checks remain available."


class ProbeBudget:
    """Count assistant responses with disposable writes/runs, not individual tools."""

    def __init__(self, tools, limit=32, *, image_plate=False):
        self.image_plate = image_plate
        self.tools = tools
        self.limit = limit
        self._rounds = set()

    def guidance(self, workflow):
        if self.image_plate and workflow == SINGLE:
            return (
                f"Use run_model on the actual plate. At most {MAX_PROBE_ROUNDS} trial "
                f"requests. Reserve the final {RESERVED_ROUNDS} for the real part and repairs."
            )
        if workflow == ASSEMBLY:
            return (
                f"At most {MAX_PROBE_ROUNDS} of {self.limit} requests may write or run "
                f"disposable trials. Reserve the final {RESERVED_ROUNDS} for the actual "
                "model, whole-assembly checks and repairs."
            )

    def _trial(self, name, arguments):
        if name == "run_model":
            if arguments.get("component_only") is not True:
                return False
        elif name not in {"write_file", "edit_file"}:
            return False

        path = self.tools.path(arguments.get("path"))
        relative = path.relative_to(self.tools.root).as_posix()
        created = name == "write_file" and not path.exists()
        return self.tools.scratch.is_trial(relative, created=created)

    def execute(self, workflow, step, name, arguments):
        plate = self.image_plate and workflow == SINGLE
        if (not plate and workflow != ASSEMBLY) or not self._trial(name, arguments):
            return self.tools.execute(name, arguments)

        # Step is one-based. A batched write and component run are allowed to
        # finish together even in the last permitted trial response.
        action = "Write the real plate and run it with component_only=false." if plate else _NEXT
        left = self.limit - RESERVED_ROUNDS - step
        if left < 0 or (
            step not in self._rounds and len(self._rounds) >= MAX_PROBE_ROUNDS
        ):
            return {
                "ok": False,
                "code": EXHAUSTED,
                "error": "Disposable trial skipped. " + action,
            }
        self._rounds.add(step)
        result = self.tools.execute(name, arguments)
        remaining = min(left, MAX_PROBE_ROUNDS - len(self._rounds))
        notice = f"{remaining} more trial requests available after this response."
        if remaining <= 1:
            notice += " " + action
        return dict(result, probe_budget=notice)
