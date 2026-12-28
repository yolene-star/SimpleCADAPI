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
    return dict(
        tokens=[sum(r[0] for r in t.values()) for t in tables],
        passed=[sum(r[1] for r in t.values()) for t in tables],
        common=[sum(t[k][0] for k in common) for t in tables],
    )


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
            dict(
                case=case,
                pair=repeat,
                passed=[a["verified"], b["verified"]],
                change_tokens=b["total_tokens"] - a["total_tokens"] if tokens else None,
                change_delivery_s=round(b["elapsed_s"] - a["elapsed_s"], 3)
                if good
                else None,
                change_first_s=round(b["first_valid_s"] - a["first_valid_s"], 3)
                if good and None not in (a["first_valid_s"], b["first_valid_s"])
                else None,
            )
        )
    return results


def summarize(rows):
    """Validate the full paid batch, including requests in failed trials."""
    from statistics import median

    pairs = paired(rows)
    if {(v["case"], v["pair"]) for v in pairs} != {
        (case, i) for i in (1, 2, 3) for case in ("hsr", "ucp")
    }:
        raise ValueError("Expected three pairs for each task")
    for row in rows:
        requests = row["requests"]
        if not 0 < len(requests) == row["attempts"] <= row["limit"]:
            raise ValueError("Request count mismatch")
        if sum(not req.get("usage") for req in requests) != row["missing_usage"]:
            raise ValueError("Missing usage mismatch")
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if (
                sum((req.get("usage") or {}).get(key, 0) for req in requests)
                != row[key]
            ):
                raise ValueError("Usage mismatch")
        if row["verified"]:
            times = [
                event["seconds"]
                for event in row["runs"]
                if event["sha256"] and event["sha256"] == row["step_sha256"]
            ]
            if not row["delivered"] or not times or min(times) != row["first_valid_s"]:
                raise ValueError("Missing verified STEP time")
    successful = {(x["case"], x["pair"]) for x in pairs if all(x["passed"])}
    result = {"pairs": pairs, "matched_pairs": len(successful)}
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
            )
        }
        totals["tools"] = sum(len(r["tools"]) for r in trials)
        for key in ("total_tokens", "elapsed_s", "first_valid_s"):
            values = [r[key] for r in matched]
            if values and (
                key != "total_tokens" or not any(r["missing_usage"] for r in matched)
            ):
                totals["matched_" + key] = dict(
                    total=round(sum(values), 3),
                    median=round(median(values), 3),
                    min=min(values),
                    max=max(values),
                )
        result[arm] = totals
    return result


def verify_geometry(rows):
    """Independently repeat the original geometric decision on each saved delivery."""
    import hashlib
    from industrial_oracle import check_step

    if not __debug__:
        raise ValueError("Run without -O to enable the independent oracle")
    for row in rows:
        name = row["trial"]
        path = ROOT / (name + ".step")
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
