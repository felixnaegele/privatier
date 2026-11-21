"""What the values settle about a column whose header points the wrong way.

The header decides first (tables.py). A few headers are ambiguous, and there the values settle it without any
guessing:

- A column called "Patient" or "Name" whose values are numbers or UUIDs holds IDs, not names.
- A column called just "Code" is a patient's code, unless the table has another column that says who each row is
  about and many different patients share the same code. Then it is a code for something else, such as a diagnosis.
- A column called "lat" or "lon" whose values are exact coordinates is where someone lives.

Anything else stays as the header says. What the user decides about a column always counts more (see Decisions).
"""

from __future__ import annotations

import math
import re
from collections import defaultdict

from .tables import _norm, classify_header, column_role, is_visit_id

NOT_PERSONAL = "NOT_PERSONAL"  # a column the header called identifying, which the values show is not about a person
_MIN_VALUES = 5
_ALL_BUT_A_FEW = 0.95
_SHARED = 0.5
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_COORDINATE_HEADER = re.compile(r"^((geo|home|gps)_)?(lat|lon|lng)$")
_COORDINATE = re.compile(r"[-+]?\d{1,3}[.,]\d{3,}")
_NAME_ROLES = ("first", "last", "full")


def _blank(value) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return isinstance(value, str) and not value.strip()


def _id_like(value) -> bool:
    """A UUID, or a number with at most a few letters (12345, PAT-0044, S99984236). Never a word with a digit in it."""
    text = str(value).strip()
    if _UUID.fullmatch(text):
        return True
    alnum = [c for c in text if c.isalnum()]
    digits = sum(c.isdigit() for c in alnum)
    return bool(alnum) and not any(c.isspace() for c in text) and digits * 2 >= len(alnum)


def _coordinate(value, high: float) -> bool:
    text = str(value).strip()
    if not _COORDINATE.fullmatch(text):
        return False
    return abs(float(text.replace(",", "."))) <= high


def settle_table(headers: list, labels: dict, rows: list[list]) -> dict[int, str]:
    """Column index -> what the values settle it is: ID, ADDRESS or NOT_PERSONAL. Columns not listed: as the header says."""
    width = max([len(headers), *(len(r) for r in rows)]) if rows or headers else 0
    out: dict[int, str] = {}
    info = []
    for i in range(width):
        header = headers[i] if i < len(headers) else None
        text = header if isinstance(header, str) and header.strip() and not header.startswith("Unnamed") else None
        label = labels.get(header) if header is not None else None
        values = [r[i] for r in rows if i < len(r) and not _blank(r[i])]
        info.append((text, label, classify_header(text, label), values))
    for i, (text, label, category, values) in enumerate(info):
        if len(values) < _MIN_VALUES:
            continue
        share = lambda test: sum(1 for v in values if test(v)) / len(values)  # noqa: E731
        if category == "PERSON" and column_role(text, label) in _NAME_ROLES and share(_id_like) >= _ALL_BUT_A_FEW:
            out[i] = "ID"
        elif category is None and text and _COORDINATE_HEADER.search(_norm(text)):
            high = 90 if _norm(text).endswith("lat") else 180
            if share(lambda v: _coordinate(v, high)) >= _ALL_BUT_A_FEW:
                out[i] = "ADDRESS"
    # Who each row is about, from the other columns that say so.
    owners = [
        i for i, (text, label, category, _) in enumerate(info)
        if out.get(i) == "ID"
        or (category == "ID" and _norm(text or "") != "code" and not is_visit_id(text, label))
        or (category == "PERSON" and column_role(text, label) in _NAME_ROLES and i not in out)
    ]
    for i, (text, label, category, values) in enumerate(info):
        if category != "ID" or _norm(text or "") != "code" or not owners or len(values) < _MIN_VALUES:
            continue
        people_of: dict[str, set] = defaultdict(set)
        rows_with: list[str] = []
        for row in rows:
            if i >= len(row) or _blank(row[i]):
                continue
            who = tuple(str(row[j]).strip() for j in owners if j < len(row) and not _blank(row[j]))
            if not who:
                continue
            value = str(row[i]).strip()
            people_of[value].add(who)
            rows_with.append(value)
        if len(rows_with) >= _MIN_VALUES:
            shared = sum(1 for v in rows_with if len(people_of[v]) >= 2) / len(rows_with)
            if shared >= _SHARED:
                out[i] = NOT_PERSONAL
    return out
