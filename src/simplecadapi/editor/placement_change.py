"""Record the measured static geometry, separate from sampled inspection poses."""

from __future__ import annotations


def check_placement(scene, geometry, poses, change, checks):
    parts = {
        part["id"]: [*part["bounds"], part["volume"], part["area"]]
        for part in geometry["parts"]
    }
    return {"static": parts, "samples": poses, "has_motion": bool(scene.motion)}
