"""Recognise requests which need occurrence-level rather than single-part checks."""

import re


def assembly_request(text):
    """Keep multi-part context when a plate or flange is only one component."""
    return bool(
        re.search(
            r"装配体|多零件|多件装配|组装|组成整机|双导轨|"
            r"(?:共|合计|总计)\s*(?:[2-9]|\d{2,}|[二两三四五六七八九十]+)\s*(?:个零件|件)|"
            r"\bassembly\b",
            text,
            re.IGNORECASE,
        )
    )
