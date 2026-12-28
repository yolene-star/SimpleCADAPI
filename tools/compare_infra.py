"""Recompute historical and matched-pair measurements without contacting a provider."""

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/evidence/infra"


def historical(folder):
    tables = []
    for name in ("baseline", "current"):
        with (folder / (name + ".csv")).open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != 6 or len({r["任务"] for r in rows}) != 6:
            raise ValueError("Duplicate or missing task")
        tables.append(
            {
                r["任务"]: (
                    int(r["总 Token"]),
                    (r.get("严格结果") or r.get("严格交付")) in {"交付", "达标"},
                )
                for r in rows
            }
        )
    if tables[0].keys() != tables[1].keys():
        raise ValueError("Different task sets")
    common = [k for k in tables[0] if all(t[k][1] for t in tables)]
    return {
        "tokens": [sum(r[0] for r in t.values()) for t in tables],
        "passed": [sum(r[1] for r in t.values()) for t in tables],
        "common": [sum(t[k][0] for k in common) for t in tables],
    }


def paired(rows):
    pairs = {}
    for row in rows:
        key = row["case"], row["pair"]
        pair = pairs.setdefault(key, {})
        if row["arm"] in pair or row["arm"] not in (0, 1):
            raise ValueError(f"Duplicate or invalid arm {key}")
        pair[row["arm"]] = row
    results = []
    for (case, repeat), pair in sorted(pairs.items()):
        if set(pair) != {0, 1}:
            raise ValueError(f"Incomplete pair {case}/{repeat}")
        a, b = pair[0], pair[1]
        for k in ("model", "image", "prompt", "rev", "limit"):
            if a[k] != b[k]:
                raise ValueError(f"Changed {k}")
        good = a["verified"] and b["verified"]
        tokens = good and not a["missing_usage"] and not b["missing_usage"]
        results.append(
            {
                "case": case,
                "pair": repeat,
                "passed": [a["verified"], b["verified"]],
                "change_tokens": b["total_tokens"] - a["total_tokens"]
                if tokens
                else None,
                "change_delivery_s": round(b["elapsed_s"] - a["elapsed_s"], 3)
                if good
                else None,
                "change_first_s": round(b["first_valid_s"] - a["first_valid_s"], 3)
                if good and None not in (a["first_valid_s"], b["first_valid_s"])
                else None,
            }
        )
    return results


def validate_trial(row):
    requests = row["requests"]
    if not 0 < len(requests) == row["attempts"] <= row["limit"]:
        raise ValueError("Request count mismatch")
    if sum(not req.get("usage") for req in requests) != row["missing_usage"]:
        raise ValueError("Missing usage mismatch")
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        if sum((req.get("usage") or {}).get(key, 0) for req in requests) != row[key]:
            raise ValueError("Usage mismatch")
    if not 0 <= row["retries"] < row["attempts"]:
        raise ValueError("Inconsistent retry count")
    for req in requests:
        usage = req.get("usage")
        if usage and (
            any(
                type(usage.get(k)) is not int or usage[k] < 0
                for k in ("prompt_tokens", "completion_tokens", "total_tokens")
            )
            or usage["prompt_tokens"] + usage["completion_tokens"]
            != usage["total_tokens"]
        ):
            raise ValueError("Invalid request usage")
    if row["verified"]:
        times = [
            event["seconds"]
            for event in row["runs"]
            if event["ok"]
            and not event.get("component")
            and event["sha256"]
            and event["sha256"] == row["step_sha256"]
        ]
        if (
            not row["delivered"]
            or not times
            or min(times) != row["first_valid_s"]
            or not 0 <= row["first_valid_s"] <= row["elapsed_s"]
        ):
            raise ValueError("Missing verified STEP time")


def summarize(rows, *, cases=("hsr", "ucp")):
    """Validate the full paid batch, including requests in failed trials."""
    from statistics import median

    pairs = paired(rows)
    if {(v["case"], v["pair"]) for v in pairs} != {
        (case, i) for i in (1, 2, 3) for case in cases
    }:
        raise ValueError("Expected three pairs for each task")
    for k in ("model", "image", "limit", "rev", "runtime", "cache", "execution"):
        if any(r.get(k) != rows[0].get(k) for r in rows):
            raise ValueError(f"Changed {k} between repetitions")
    for case in cases:
        if len({r["prompt"] for r in rows if r["case"] == case}) != 1:
            raise ValueError("Changed prompt between repetitions")
    for row in rows:
        name = f"{row['case']}-{row['pair']}-{row['arm']}"
        if row["trial"] != name or row["limit"] != 32:
            raise ValueError("Unexpected trial name or budget")
        validate_trial(row)
    successful = {(x["case"], x["pair"]) for x in pairs if all(x["passed"])}
    measured = {(x["case"], x["pair"]) for x in pairs if x["change_tokens"] is not None}
    result = {
        "pairs": pairs,
        "matched_pairs": len(successful),
        "token_pairs": len(measured),
    }
    wins, savings, sensitivity = {}, {}, {}
    result.update(wins=wins, savings_percent=savings, leave_one_out_percent=sensitivity)
    for arm in (0, 1):
        trials = [row for row in rows if row["arm"] == arm]
        matched = [row for row in trials if (row["case"], row["pair"]) in successful]
        totals = {
            key: round(sum(r[key] for r in trials), 3)
            for key in (
                "verified",
                "attempts",
                "missing_usage",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "elapsed_s",
                "repairs",
                "retries",
            )
        }
        # Keep the sums of known counters, but never label a partial sum as a bill.
        totals["complete_total_tokens"] = (
            None if totals["missing_usage"] else totals["total_tokens"]
        )
        totals["tools"] = sum(len(r["tools"]) for r in trials)
        for key in ("total_tokens", "elapsed_s", "first_valid_s"):
            values = [
                r[key]
                for r in matched
                if key != "total_tokens" or (r["case"], r["pair"]) in measured
            ]
            if values:
                totals["matched_" + key] = {
                    "total": round(sum(values), 3),
                    "median": round(median(values), 3),
                    "min": min(values),
                    "max": max(values),
                }
        result[arm] = totals
    for key, delta in (
        ("total_tokens", "change_tokens"),
        ("elapsed_s", "change_delivery_s"),
        ("first_valid_s", "change_first_s"),
    ):
        wins[key] = sum(p[delta] is not None and p[delta] < 0 for p in pairs)
        totals = [result[a].get("matched_" + key, {}).get("total") for a in (0, 1)]
        savings[key] = (
            round(100 * (1 - totals[1] / totals[0]), 2) if totals[0] else None
        )
        # See whether one unusually costly pair drives the sign of the savings.
        # Only omit whole, eligible pairs. Never impute missing usage or failures.
        eligible = measured if key == "total_tokens" else successful
        sensitivity[key] = {}
        if len(eligible) >= 3:
            for case, pair in sorted(eligible):
                retained = eligible - {(case, pair)}
                a, b = [
                    sum(
                        r[key]
                        for r in rows
                        if r["arm"] == arm and (r["case"], r["pair"]) in retained
                    )
                    for arm in (0, 1)
                ]
                sensitivity[key][f"{case}-{pair}"] = (
                    round(100 * (1 - b / a), 2) if a else None
                )
    return result


def verify_geometry(rows, folder=ROOT):
    """Independently repeat the original geometric decision on each saved delivery."""
    import hashlib

    from industrial_oracle import check_step

    if not __debug__:
        raise ValueError("Run without -O to enable the independent oracle")
    for row in rows:
        name = row["trial"]
        path = folder / (name + ".step")
        if not row["delivered"]:
            if path.exists() or row["verified"]:
                raise ValueError(f"Unexpected STEP for {name}")
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["step_sha256"]:
            raise ValueError(f"STEP digest mismatch for {name}")
        try:
            check_step(path, row["case"], 1)
        except AssertionError as error:
            if row["verified"]:
                raise
            print(name, "reproduced mismatch", error, flush=True)
        else:
            if not row["verified"]:
                raise ValueError(f"Unreproduced mismatch for {name}")
            print(name, "verified", flush=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--geometry",
        action="store_true",
        help="Recheck archived STEP files (include test in PYTHONPATH)",
    )
    args = parser.parse_args()
    print(json.dumps(historical(ROOT), indent=2))
    rows = json.loads((ROOT / "trials.json").read_text("utf8"))
    print(json.dumps(summarize(rows), indent=2))
    if args.geometry:
        verify_geometry(rows)
