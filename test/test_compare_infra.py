from pathlib import Path

import pytest

from tools.compare_infra import historical, paired


def test_original_pair():
    totals = historical(Path("docs/evidence/infra"))
    assert totals["tokens"] == [7633029, 7091675]
    assert totals["common"] == [3973552, 3957609]
    assert totals["passed"] == [5, 5]


def test_reject_duplicates_and_changed_budget():
    a = {
        "trial": "ucp-1-0",
        "case": "ucp",
        "pair": 1,
        "arm": 0,
        "verified": True,
        "limit": 32,
        "model": "fixture",
        "image": "image",
        "prompt": "prompt",
        "rev": "id",
        "total_tokens": 300,
        "missing_usage": 0,
        "elapsed_s": 1,
        "first_valid_s": 0.8,
    }
    b = dict(a, arm=1, trial="ucp-1-1", total_tokens=200)
    assert paired([a, b])[0]["change_tokens"] == -100
    with pytest.raises(ValueError):
        paired([a, a])
    with pytest.raises(ValueError):
        paired([a, dict(b, limit=31)])
    assert paired([a, dict(b, verified=False)])[0]["change_tokens"] is None
    assert paired([a, dict(b, missing_usage=1)])[0]["change_tokens"] is None


def test_archive_accounts_for_every_request():
    import json

    from tools.compare_infra import summarize

    rows = json.loads(Path("docs/evidence/infra/trials.json").read_bytes())
    report = summarize(rows)
    assert len(rows) == 12 and len(report["pairs"]) == 6
    assert sum(report[arm]["attempts"] for arm in (0, 1)) <= 384
    rows[-1]["total_tokens"] += 1
    with pytest.raises(ValueError, match="Usage mismatch"):
        summarize(rows)


def ucp_rows():
    import json

    data = json.loads(Path("docs/evidence/infra/trials.json").read_bytes())
    return [row for row in data if row["case"] == "ucp"]


def test_repeat_trial_uses_comparable_pairs_only():
    from tools.compare_infra import summarize

    rows = ucp_rows()
    result = summarize(rows, cases=("ucp",))
    assert result["matched_pairs"] == result["token_pairs"] == 1
    assert result["wins"]["total_tokens"] == 1
    assert result[0]["matched_total_tokens"]["total"] == 2440542
    req = rows[2]["requests"][0]
    usage = req.pop("usage")
    rows[2]["missing_usage"] += 1
    for key, value in usage.items():
        rows[2][key] -= value
    result = summarize(rows, cases=("ucp",))
    assert result["matched_pairs"] == 1 and result["token_pairs"] == 0
    assert result[rows[2]["arm"]]["complete_total_tokens"] is None
    assert result[1 - rows[2]["arm"]]["complete_total_tokens"] > 0
    assert all("matched_total_tokens" not in result[a] for a in (0, 1))
    assert result["savings_percent"]["total_tokens"] is None
    assert result["savings_percent"]["elapsed_s"] > 0


@pytest.mark.parametrize("key", ["rev", "image", "cache", "model", "runtime", "prompt"])
def test_reject_configuration_drift_between_repetitions(key):
    from tools.compare_infra import summarize

    rows = ucp_rows()
    for r in rows[-2:]:
        r[key] = "different"
    with pytest.raises(ValueError, match="Changed"):
        summarize(rows, cases=("ucp",))


def test_reject_component_or_failed_step_as_first_verified_time():
    from tools.compare_infra import summarize

    for flag, value in [("component", True), ("ok", False)]:
        rows = ucp_rows()
        rows[1]["runs"][-1][flag] = value
        with pytest.raises(ValueError, match="STEP time"):
            summarize(rows, cases=("ucp",))


def test_omitting_whole_pairs_reveals_an_outlier_without_imputing_usage():
    import json

    from tools.compare_infra import summarize

    rows = json.loads(Path("docs/evidence/infra/retest/trials.json").read_bytes())
    report = summarize(rows, cases=("ucp",))
    by_pair = report["leave_one_out_percent"]
    assert report["savings_percent"]["total_tokens"] > 0
    assert by_pair["total_tokens"]["ucp-1"] == round(
        100 * (1 - (1196397 + 1559098) / (1054579 + 1400220)), 2
    )
    assert by_pair["elapsed_s"]["ucp-1"] < 0
    assert by_pair["total_tokens"]["ucp-3"] > 0
    row = rows[-1]
    req = row["requests"][0]
    for k, v in req.pop("usage").items():
        row[k] -= v
    row["missing_usage"] += 1
    smaller = summarize(rows, cases=("ucp",))["leave_one_out_percent"]
    assert smaller["total_tokens"] == {}
    assert smaller["first_valid_s"] == by_pair["first_valid_s"]
