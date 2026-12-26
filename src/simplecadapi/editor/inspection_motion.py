"""Discrete assembly motion checks, with the same transform order as inspection/motion.ts."""

import math

import numpy as np


def joint_matrix(key, joints, values):
    matrix = np.eye(4)
    for joint in joints:
        if not any(key == t or key.startswith(t + "/") for t in joint["targets"]):
            continue
        delta = values.get(joint["id"], joint["rest"]) - joint["rest"]
        axis = np.asarray(joint["axis"], dtype=float)
        step = np.eye(4)
        if joint["kind"] == "prismatic":
            step[:3, 3] = axis * delta
        else:
            x, y, z = axis
            cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
            angle = math.radians(delta)
            rotation = (
                np.eye(3)
                + math.sin(angle) * cross
                + (1 - math.cos(angle)) * (cross @ cross)
            )
            step[:3, :3] = rotation
            origin = np.asarray(joint["origin"])
            step[:3, 3] = origin - rotation @ origin
        matrix = matrix @ step
    return matrix


def validate_pose(joints, pose):
    limits = {joint["id"]: joint for joint in joints}
    if not isinstance(pose, dict) or not pose:
        raise ValueError("Expected joint values for each sample")
    for name, value in pose.items():
        if (
            name not in limits
            or type(value) not in (int, float)
            or not limits[name]["min"] <= value <= limits[name]["max"]
        ):
            raise ValueError(f"Unknown or out-of-range joint {name}")
