from pathlib import Path

import pytest

from tools.compare_infra import historical, paired


def test_original_pair():
    totals = historical(Path("docs/evidence/infra"))
    assert totals["tokens"] == [7633029, 7091675]
    assert totals["common"] == [3973552, 3957609]
    assert totals["passed"] == [5, 5]


def test_reject_duplicates_and_changed_budget():
    a = dict(
        trial="ucp-1-0",
        case="ucp",
        pair=1,
        arm=0,
        verified=True,
        limit=32,
        model="fixture",
        image="image",
        prompt="prompt",
        rev="id",
        total_tokens=300,
        missing_usage=0,
        elapsed_s=1,
        first_valid_s=0.8,
    )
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
