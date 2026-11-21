"""Measures Privatier on held-out tables of made-up people, where the answer for who is who is known.

    .venv/bin/python tools/validate_tables.py <febrl|mainzelliste|splink> <csv file> [--ai] [--limit N]

The data sets were made to test record linkage: each person appears once or several times, sometimes with typing
errors, and a column says which rows are the same person. That column is taken out before Privatier sees the table
and kept as the answer key. Three made-up clinical columns are added (a score, a diagnosis code and a visit date):
level 1 must give them back exactly.

- FEBRL (BSD-3, https://github.com/J535D165/recordlinkage): Australian names, addresses, birth dates, ID numbers.
- Mainzelliste test data (CC BY 4.0, https://doi.org/10.5281/zenodo.3695362): German names, birth day, month and year
  in three columns.
- Splink fake_1000 (MIT, https://github.com/moj-analytical-services/splink_datasets): English names, birth dates,
  cities, emails.

Checks: every identifying column changed in every filled cell (birth dates: only the year is left); every original
identifying value is gone from the copy; the added clinical columns are unchanged; two different people never share
a code (namesakes are never merged); identical rows of one person get one code; restoring gives back the file exactly.
Prints counts and column names only.
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from privatier.engine import KEY_FILE, anonymize_folder, restore_folder  # noqa: E402

PASSWORD = "validation password"
# name: (column with the person, columns that must change, birth date columns, columns that must stay)
SETS = {
    "febrl": ("rec_id", ["given_name", "surname", "address_1", "address_2", "suburb", "postcode", "soc_sec_id",
                         "street_number"], ["date_of_birth"], ["state"]),
    "mainzelliste": ("id", ["vorname", "nachname"], ["geburtstag", "geburtsmonat"], ["geburtsjahr"]),
    "splink": ("cluster", ["first_name", "surname", "city", "email"], ["dob"], []),
}
CLINICAL = ["score", "icd10", "visit_date"]
MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "."}


def person_of(name: str, value: str) -> str:
    if name in ("febrl", "mainzelliste"):  # rec-12-org, rec-12-dup-0
        return value.split("-")[1]
    return value


def read(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [[c.strip() for c in r] for r in csv.reader(f, skipinitialspace=True)]
    return rows[0], rows[1:]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", choices=SETS)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--ai", action="store_true")
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument("--show", action="store_true", help="print leftover words (public made-up data only)")
    args = parser.parse_args()
    who_col, must_change, births, must_stay = SETS[args.name]
    header, rows = read(args.csv)
    rows = rows[: args.limit]
    who = [person_of(args.name, r[header.index(who_col)]) for r in rows]
    keep = [i for i, h in enumerate(header) if h not in (who_col, "unique_id")]
    rnd = random.Random(7)
    codes = ["I10", "E11.9", "J45.0", "C50.4", "F32.1", "M54.5"]
    table = [[header[i] for i in keep] + CLINICAL]
    for r in rows:
        table.append([r[i] for i in keep] + [f"{rnd.randint(0, 40)}.{rnd.randint(0, 9)}", rnd.choice(codes),
                                             f"2023-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"])
    head = table[0]
    work = Path(tempfile.mkdtemp(prefix="privatier_tables_"))
    problems = 0
    try:
        source = work / "Study"
        source.mkdir()
        with open(source / "people.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(table)
        out, keys = work / "copy", work / "key"
        summary = anonymize_folder(source, PASSWORD, output_dir=out, work_dir=keys, use_ai=args.ai, level=1)
        _, after = read(out / "people.csv")
        before = table[1:]
        print(f"\n{args.name}: {len(before)} rows, {len(set(who))} different people, level 1, local AI "
              f"{'on' if args.ai else 'off'}. Files with errors: {len(summary.errors)}. Rows in the copy: {len(after)}")
        if len(after) != len(before):
            print("TOTAL PROBLEMS: 1 (row count)")
            return
        col = {h: i for i, h in enumerate(head)}
        for title, columns, want in (("must change", must_change, "change"), ("birth date", births, "birth"),
                                     ("must stay exactly", must_stay + CLINICAL, "stay")):
            for c in columns:
                i = col[c]
                # "na", "n/a", "null": the usual markers for a missing value, not a value
                pairs = [(b[i], a[i]) for b, a in zip(before, after) if b[i].strip().casefold() not in MISSING]
                changed = sum(1 for b, a in pairs if b != a)
                if want == "birth":  # only the year may be left
                    bad = sum(1 for b, a in pairs if b == a and not (len(b) == 4 and b.isdigit()))
                else:
                    bad = (len(pairs) - changed) if want == "change" else changed
                problems += bad > 0
                print(f"  {title:18} {c:15} changed {changed:>6} of {len(pairs):<6}{'   <-- PROBLEM: ' + str(bad) if bad else ''}")
        # Every original identifying value (4 characters or more), anywhere in the copy.
        copy_text = (out / "people.csv").read_text(encoding="utf-8-sig")
        values = {b[col[c]] for b in before for c in must_change if len(b[col[c]]) >= 4 and not b[col[c]].isdigit()}
        words = set(re.findall(r"\w+", copy_text.lower()))
        cells = {c for line in csv.reader(copy_text.splitlines()) for c in line}
        left = sorted(v for v in values if v in cells or all(w in words for w in re.findall(r"\w+", v.lower())))
        print(f"Original identifying words still found in the copy: {len(left)} of {len(values)}")
        if left and args.show:  # public made-up data only
            print("  ", left[:20])
        problems += bool(left)
        # The person code: the first must-change name column's replacement, with the birth date, says who it is.
        first, last = col[must_change[0]], col[must_change[1]]
        code_people: dict[tuple, set] = defaultdict(set)
        same_rows: dict[tuple, set] = defaultdict(set)
        for w, b, a in zip(who, before, after):
            if b[first] == "" and b[last] == "":
                continue  # a row without a name has no person code
            code_people[(a[first], a[last])].add(w)
            # Rows identical in every identifying cell are the same person for sure; rows that differ (another ID
            # number, a typo) may rightly be kept apart, since Privatier never assumes.
            same_rows[tuple(b[col[c]] for c in must_change + births + must_stay)].add((a[first], a[last]))
        merged = sum(1 for people in code_people.values() if len(people) > 1)
        rows_merged = sum(1 for w, a in zip(who, after) if len(code_people[(a[first], a[last])]) > 1)
        print(f"Codes shared by two different people (must be 0): {merged}  (rows affected: {rows_merged})")
        split = sum(1 for codes in same_rows.values() if len(codes) > 1)
        print(f"Identical rows of one person with different codes (must be 0): {split}")
        problems += merged > 0 or split > 0
        results = work / "results"
        shutil.copytree(out, results)
        restore_folder(results, keys / KEY_FILE, PASSWORD, output_dir=work / "restored")
        exact = (work / "restored" / "people.csv").read_bytes() == (source / "people.csv").read_bytes()
        print(f"Restored file identical to the original, byte for byte: {exact}")
        problems += not exact
        print(f"\nTOTAL PROBLEMS: {problems}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
