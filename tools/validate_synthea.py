"""Measures Privatier on tables: Synthea's made-up patient records (https://synthetichealth.github.io/synthea,
Apache 2.0), the sample "synthea_sample_data_csv_apr2020" with 1,171 patients.

    .venv/bin/python tools/validate_synthea.py <folder with patients.csv and conditions.csv> [--ai]

The columns are known, so the answer key is fixed in advance: which columns identify a person and must change,
which must come out exactly as they went in (level 1 loses no information), and that one patient gets the same
code in both tables. It also looks for every original identifying value anywhere in the copy, and checks that
restoring gives back the original files exactly. Prints counts and column names only.
"""

from __future__ import annotations

import argparse
import csv
import io
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from privatier.engine import KEY_FILE, anonymize_folder, restore_folder  # noqa: E402

PASSWORD = "validation password"
TABLES = ("patients.csv", "conditions.csv")

# The answer key, decided from Synthea's documentation before running.
MUST_CHANGE = {
    "patients.csv": ["Id", "BIRTHDATE", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN", "ADDRESS", "LAT", "LON"],
    "conditions.csv": ["PATIENT"],
}
PLACE = {"patients.csv": ["CITY", "ZIP", "COUNTY", "BIRTHPLACE"]}  # identifying in some rules (HIPAA), reported apart
MUST_STAY = {
    "patients.csv": ["DEATHDATE", "PREFIX", "SUFFIX", "MARITAL", "RACE", "ETHNICITY", "GENDER", "STATE",
                     "HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE"],
    "conditions.csv": ["START", "STOP", "CODE", "DESCRIPTION"],
}
OTHER = {"conditions.csv": ["ENCOUNTER"]}  # a visit number: not a person, reported apart


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def share_changed(before: list[dict], after: list[dict], column: str) -> tuple[int, int]:
    pairs = [(b[column], a[column]) for b, a in zip(before, after) if b[column] != ""]
    return sum(1 for b, a in pairs if b != a), len(pairs)


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "–"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ai", action="store_true")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="privatier_synthea_"))
    problems = 0
    try:
        source = work / "Synthea"
        source.mkdir()
        for name in TABLES:
            shutil.copy(args.folder / name, source / name)
        output, keys = work / "Synthea_copy", work / "Synthea_key"
        summary = anonymize_folder(source, PASSWORD, output_dir=output, work_dir=keys, use_ai=args.ai, level=1)
        print(f"\nSynthea, {len(read(source / 'patients.csv'))} patients, level 1, local AI {'on' if args.ai else 'off'}. "
              f"Files with errors: {len(summary.errors)}")
        for name in TABLES:
            before, after = read(source / name), read(output / name)
            print(f"\n{name}: {len(before)} rows, rows in the copy: {len(after)}, same headers: {list(before[0]) == list(after[0])}")
            if len(before) != len(after):
                problems += 1
                continue
            for title, columns, want in (("must change", MUST_CHANGE, "change"), ("place", PLACE, None),
                                         ("must stay exactly", MUST_STAY, "stay"), ("other", OTHER, None)):
                for column in columns.get(name, []):
                    changed, n = share_changed(before, after, column)
                    bad = (want == "change" and changed < n) or (want == "stay" and changed > 0)
                    problems += bad
                    print(f"  {title:18} {column:20} changed {changed:>6} of {n:<6} {pct(changed, n):>7}{'   <-- PROBLEM' if bad else ''}")
        # One patient, one code, in both tables.
        p_before, p_after = read(source / "patients.csv"), read(output / "patients.csv")
        code_of = {b["Id"]: a["Id"] for b, a in zip(p_before, p_after)}
        c_before, c_after = read(source / "conditions.csv"), read(output / "conditions.csv")
        same = sum(1 for b, a in zip(c_before, c_after) if code_of.get(b["PATIENT"]) == a["PATIENT"])
        print(f"\nSame patient code in both tables: {same} of {len(c_before)} condition rows")
        problems += same != len(c_before)
        # Every original identifying value, looked for anywhere in the copy.
        copy_text = "\n".join((output / n).read_text(encoding="utf-8-sig") for n in TABLES)
        values = {r[c] for r in p_before for c in MUST_CHANGE["patients.csv"] if c not in ("BIRTHDATE",) and len(r[c]) >= 4}
        left = sum(1 for v in values if v in copy_text)
        print(f"Original identifying values still found anywhere in the copy: {left} of {len(values)}")
        problems += left > 0
        # A birth date can also be the date of something else (Synthea starts many conditions at birth). Level 1 keeps
        # such dates on purpose; levels 2 to 4 reduce them. Counted apart, as information.
        births = {r["BIRTHDATE"] for r in p_before}
        also = sum(1 for b in births if b in copy_text)
        print(f"Birth dates that also appear as another date (kept at level 1 by design): {also} of {len(births)}")
        # Restoring.
        results = work / "Results"
        shutil.copytree(output, results)
        restore_folder(results, keys / KEY_FILE, PASSWORD, output_dir=work / "Results_restored")
        for name in TABLES:
            exact = (work / "Results_restored" / name).read_bytes() == (source / name).read_bytes()
            rows_same = read(work / "Results_restored" / name) == read(source / name)
            print(f"Restored {name}: byte for byte {'identical' if exact else 'different'}, every cell {'identical' if rows_same else 'DIFFERENT'}")
            problems += not rows_same
        print(f"\nTOTAL PROBLEMS: {problems}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
