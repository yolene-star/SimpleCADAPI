"""Keep the selected assembly workflow moving without choosing geometry or tools for it."""

from __future__ import annotations

import json
import os
import re

from . import assembly_guidance
from .isolated_draft import followup
from .probe_budget import ASSEMBLY, EXHAUSTED, RESERVED_ROUNDS, SINGLE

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

    def __init__(self, prompt, resumed, limit, *, plate=None):
        self.plate = plate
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
        self.hints = assembly_guidance.enabled()
        self._guided = False
        self._component = None

    def active(self, workflow):
        return self.requested and (
            workflow == ASSEMBLY or (self.plate is not None and workflow == SINGLE)
        )

    def guidance(self, workflow):
        if self.plate is not None and workflow == SINGLE and self.active(workflow):
            if not self._guided:
                from .image_plate import example

                self._guided = True
                return {
                    "instructions": "PLATE_MM is already measured locally. Use the SDK example "
                    "to avoid probing OCP. Inspect existing files before editing. Preserve "
                    "other features. Write the actual notebook, then run_model on it with "
                    "component_only=false and check every measured hole before delivery.",
                    "example": example(self.plate),
                }
            return None
        if self.hints and not self._guided and self.active(workflow):
            self._guided = True
            return assembly_guidance.guidance(
                docker=os.environ.get("SCA_AGENT_EXECUTION") == "docker"
            )
        return None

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
                self._component = None
            else:
                # A later success in the same batch cannot clear an earlier failure.
                if self._work_step != step or self._component is not False:
                    self._component = bool(result.get("ok"))
        elif result.get("written"):
            self.source = True
            self.whole = None
            self._component = None
        else:
            return
        self.lookups = 0
        self._work_step = step

    def _action(self, step):
        if self.whole is False:
            return "repair", "Repair the reported failure and rerun the whole assembly."
        if not self.source and not self.resumed:
            if self.hints and step >= 4:
                return "start", (
                    "Use the SDK evidence already collected. Save real source now. "
                    "Batch independent notebooks and check the parts."
                )
            action = "Write actual part and assembly notebooks using the SDK guidance."
            if not self.paused:
                action = "Batch any missing required reads. " + action
            return "start", action
        phase = self.resumed if self.resumed and not self.source else "assembly"
        if self.hints and phase == "assembly":
            if self._component is False:
                return (
                    phase,
                    "Repair the failing component, verify it and test the whole assembly.",
                )
            if self._component is True:
                return phase, (
                    "When the remaining part checks pass, compose and run the whole assembly now. "
                    "Keep one final assembly output."
                )
            return phase, (
                "Batch required part checks. Then write the entry and run the whole "
                "assembly with interference=true. Use one final public output."
            )
        intro = "" if phase == "assembly" else f"Inspect and continue the {phase}. "
        return phase, intro + (
            "Complete the entry and run the whole assembly (component_only=false). "
            "Component checks cannot deliver."
        )

    def _deadline(self, phase, step, urgent):
        if urgent and self.hints and step < self.limit:
            return (
                "Run the whole model before the last request. Reserve the final reply "
                "for measured results and unverified details."
            )
        if urgent:
            return "Use these last requests for the whole model and repairs."
        if not self.hints:
            return f"Aim for a whole run by request {self.limit - RESERVED_ROUNDS}."
        target = max(1, self.limit // 2)
        if phase == "repair":
            return "Focus on the reported error."
        if step >= target:
            return "Prioritize a whole run and reserve time for repairs."
        return f"Aim for the first whole run by request {target}."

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
        plate = workflow == SINGLE
        if plate:
            if self.whole is False:
                phase, action = (
                    "repair",
                    "Repair the reported failure and recheck the plate.",
                )
            elif self.source:
                phase, action = (
                    "verify",
                    "Run the plate notebook with component_only=false.",
                )
            else:
                phase, action = (
                    "start",
                    "Use the measured dimensions to write the plate notebook.",
                )
            deadline = "Save time for full verification. Scratch tests cannot deliver."
        else:
            phase, action = self._action(step)
            deadline = self._deadline(phase, step, urgent)
        if self.paused:
            action = (
                "Reference tools paused for this reply only. Inspect files, implement or verify now. "
                + action
            )
        unit = "request" if remaining == 1 else "requests"
        hint = f"{remaining} {unit} left including this one. {action} {deadline}"
        latest = messages[-1]
        result = json.loads(latest["content"])
        key = "plate_progress" if plate else "assembly_progress"
        if not isinstance(result, dict) or key in result:
            result = {"result": result}
        messages[-1] = dict(
            latest,
            content=json.dumps({**result, key: hint}, ensure_ascii=False),
        )
        return {"phase": phase, "remaining": remaining, "paused": self.paused}
