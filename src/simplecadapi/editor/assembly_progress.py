"""Keep the selected assembly workflow moving without choosing geometry or tools for it."""

from __future__ import annotations

import json
import re

from .isolated_draft import followup
from .probe_budget import ASSEMBLY, EXHAUSTED, RESERVED_ROUNDS

REFERENCES = {"read_skill", "api_reference"}
LOOKUP_ROUNDS = 6
LATE_LOOKUP_ROUNDS = 2
_BUILD = re.compile(
    r"建模|创建|新建|生成|搭建|从空|组装|做一[个套]|制作|构建|运行整机|"
    r"\b(?:build|create|generate|make|assemble|run)\b",
    re.IGNORECASE,
)
_READ_ONLY = re.compile(
    r"如何|为什么|怎么|能否|解释|只看|只查|仅查看|只读|只需说明|[?？]|"
    r"(?:不要|无需|不必|不用|请勿|禁止)(?:实际|进行|再)?(?:改动?|修改|写|创建|生成|建模|运行)|"
    r"\b(?:how|why|explain|read.only|(?:do not|don't) (?:build|edit|write|change|create|run))\b",
    re.IGNORECASE,
)


class AssemblyProgress:
    """One observation per provider reply, independent of tool fan-out and retries."""

    def __init__(self, prompt, resumed, limit):
        self.limit = limit
        self.resumed = resumed and resumed["kind"]
        self.requested = bool(
            self.resumed
            or (
                not _READ_ONLY.search(prompt)
                and (_BUILD.search(prompt) or followup(prompt))
            )
        )
        self.lookups = 0
        self.source = False
        self.whole = None
        self.paused = False
        self._lookup_step = self._work_step = 0

    def active(self, workflow):
        return self.requested and workflow == ASSEMBLY

    def observe(self, step, name, args, result, tools):
        if name in REFERENCES:
            if step not in (self._lookup_step, self._work_step) and not self.paused:
                self.lookups += 1
                self._lookup_step = step
            return
        if name not in {"write_file", "edit_file", "run_model"}:
            return
        if result.get("code") == EXHAUSTED:
            return
        path = str(result.get("written") or args.get("path", "")).replace("\\", "/")
        if (
            not path.endswith(".py")
            or tools.scratch.is_trial(path)
            or path == "probe.py"
        ):
            return
        if name == "run_model":
            if args.get("component_only") is not True:
                self.whole = bool(result.get("ok"))
        elif result.get("written"):
            self.source = True
            self.whole = None
        else:
            return
        self.lookups = 0
        self._work_step = step

    def prepare(self, workflow, step, messages, available):
        """Project current feedback onto the last tool only. Leave the log and prefix intact."""
        if not self.active(workflow) or self.whole is True:
            self.paused = False
            return None
        remaining = self.limit - step + 1
        urgent = remaining <= RESERVED_ROUNDS
        self.paused = self.lookups >= (LATE_LOOKUP_ROUNDS if urgent else LOOKUP_ROUNDS)
        if self.paused:
            self.lookups = 0
            available[:] = [
                t for t in available if t["function"]["name"] not in REFERENCES
            ]
        if self.whole is False:
            phase = "repair"
            action = "Repair the reported failure and rerun the whole assembly."
        elif self.source or self.resumed:
            phase = self.resumed if self.resumed and not self.source else "assembly"
            action = (
                "" if phase == "assembly" else f"Inspect and continue the {phase}. "
            )
            action += (
                "Complete the entry and run the whole assembly (component_only=false). "
                "Component checks cannot deliver."
            )
        else:
            phase = "start"
            action = "Write actual part and assembly notebooks using the SDK guidance."
            if not self.paused:
                action = "Batch any missing required reads. " + action
        if self.paused:
            action = (
                "Reference tools paused for this reply only. Inspect files, implement or verify now. "
                + action
            )
        deadline = (
            "Use these last requests for the whole model and repairs."
            if urgent
            else f"Aim for a whole run by request {self.limit - RESERVED_ROUNDS}."
        )
        unit = "request" if remaining == 1 else "requests"
        hint = f"{remaining} {unit} left including this one. {action} {deadline}"
        latest = messages[-1]
        result = json.loads(latest["content"])
        if not isinstance(result, dict) or "assembly_progress" in result:
            result = {"result": result}
        messages[-1] = dict(
            latest,
            content=json.dumps(
                dict(result, assembly_progress=hint), ensure_ascii=False
            ),
        )
        return {"phase": phase, "remaining": remaining, "paused": self.paused}
