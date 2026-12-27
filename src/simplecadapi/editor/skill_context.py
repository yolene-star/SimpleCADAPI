"""Limit retransmission of supplemental SDK pages, never their first delivery."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from itertools import groupby

# Keep recent batches whole, even when one batch exceeds the soft allowance.
RECENT_ROUNDS = 2
SUPPLEMENT_CHARS = 16_000
# A short standalone SDK signature and its example cost little to retain and
# save a fresh provider request when the model starts implementing a part.
SMALL_PAGE = 2_048
REOPEN = (
    "Already read. Use the folded index. For a missing detail only, "
    "call read_skill(pages=[path], full=true)."
)


@lru_cache(maxsize=256)
def _outline(text):
    """Keep navigation and short rule labels from the SDK, never code comments."""
    fence = ""
    titles = []
    rules = []
    for line in text.splitlines():
        if fence:
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            fence = marker[1]
        elif len(titles) < 6 and (heading := re.match(r"^#{1,3}\s+(.+)", line)):
            titles.append(heading[1].strip()[:80])
        elif len(rules) < 8 and (
            label := re.match(r"^(?:\d+\. )?\*\*(.{4,100}?\.)\*\*", line)
        ):
            rules.append(label[1])
    outline = " · ".join(titles)[:320] or "SDK reference"
    return " ".join([outline, *rules])


def fold_pages(outgoing, reads, current_round, pinned):
    """Project full read_skill results into an outbound copy of this turn.

    Track both full reads and already_read hits. A hit renews a page's lifetime
    even though its text lives in an earlier tool response.
    """
    batches = {}
    latest = {}
    touched = {}
    for index, turn in reads:
        try:
            batch = json.loads(outgoing[index]["content"])
        except (TypeError, ValueError):
            continue
        if not isinstance(batch, dict) or batch.get("ok") is False or "error" in batch:
            continue
        pages = batch.get("pages")
        if not isinstance(pages, dict):
            continue
        batches[index] = batch
        for path, body in pages.items():
            if (
                path in pinned
                or path.startswith("references/workflows/")
                or not isinstance(body, str)
                or len(body) <= SMALL_PAGE
            ):
                continue
            latest[path] = index
            touched[path] = turn
        for path in batch.get("already_read", ()):
            if path in latest:
                touched[path] = turn

    # Apply the limit to whole request batches, never to a slice of a page.
    used = 0
    archived = set()
    by_recency = sorted(touched, key=touched.get, reverse=True)
    for turn, paths in groupby(by_recency, key=touched.get):
        paths = list(paths)
        used += sum(len(batches[latest[p]]["pages"][p]) for p in paths)
        if used > SUPPLEMENT_CHARS and current_round - turn >= RECENT_ROUNDS:
            archived.update(paths)

    saved = 0
    for index, batch in batches.items():
        pages = batch["pages"]
        folded = {
            path: _outline(body)
            for path, body in pages.items()
            if path in archived or latest.get(path, index) != index
        }
        if not folded:
            continue
        batch["pages"] = {p: body for p, body in pages.items() if p not in folded}
        batch["folded"] = folded
        batch["reopen"] = REOPEN
        content = json.dumps(batch, ensure_ascii=False)
        saved += len(outgoing[index]["content"]) - len(content)
        outgoing[index] = {**outgoing[index], "content": content}
    return archived, saved
