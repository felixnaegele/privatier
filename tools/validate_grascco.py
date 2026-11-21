"""Measures how well Privatier finds identifiers, on GraSCCo_PHI: 63 made-up German clinical letters in which people
marked every identifier by hand (Lohr et al. 2024, CC BY 4.0, https://doi.org/10.5281/zenodo.11502329; texts by
Schulz 2022, https://doi.org/10.5281/zenodo.6539131). The same letters translated, with English names and places and
the same marks: MultiGraSCCo (Baroud et al. 2026, CC BY 4.0, https://doi.org/10.5281/zenodo.19489040).

    .venv/bin/python tools/validate_grascco.py <folder with the *_phi.json files> [--ai] [--level 1]
    .venv/bin/python tools/validate_grascco.py <MultiGraSCCo_v2/English_PHI.json> [--ai]

It also reads two held-out sets of made-up letters, generated with every identifier marked (each split in half by a
fixed hash of the document id: "dev" may be looked at while improving the rules, "test" is only ever measured):
SPARCLING-DE, 1,019 German discharge letters (Apache 2.0, https://huggingface.co/datasets/Matt00n/SPARCLING-DE), and
the health records of Nemotron-PII, English (CC BY 4.0, https://huggingface.co/datasets/nvidia/Nemotron-PII).

    .venv/bin/python tools/validate_grascco.py <SPARCLING-DE dataset.jsonl | Nemotron health .jsonl> --split test --ai

For each marked identifier it checks whether Privatier replaced it in the copy (all of it, part of it, or nothing).
It also counts words Privatier replaced although nobody marked them, and whether restoring gives back the original
letter exactly. Prints counts per kind of identifier, no text.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from privatier.engine import KEY_FILE, anonymize_folder, restore_folder  # noqa: E402

PASSWORD = "validation password"
ARGS = None

# What level 1 is designed to replace, and what it keeps on purpose (README, "Privacy levels").
REPLACED_AT_LEVEL_1 = {
    "NAME_PATIENT", "NAME_DOCTOR", "NAME_RELATIVE", "NAME_EXT", "NAME_USERNAME", "ID", "CONTACT_PHONE",
    "CONTACT_FAX", "CONTACT_EMAIL", "LOCATION_STREET", "LOCATION_ZIP", "LOCATION_CITY", "LOCATION_HOSPITAL",
    "LOCATION_ORGANIZATION", "CONTACT_URL", "DATE_BIRTH", "LOCATION_COORDINATE",
}
KEPT_BY_DESIGN = {
    "DATE": "in tables a date keeps day and month; in letters a full date becomes a date code that restoring puts back",
    "AGE": "age stays exact at levels 1 and 2",
    "NAME_TITLE": "a title such as 'Dr.' or 'Frau' does not identify anyone",
    "PROFESSION": "a profession is not replaced",
    "LOCATION_COUNTRY": "a country is not replaced",
    "LOCATION_STATE": "a state or region is not replaced",
    "LOCATION_COUNTY": "a county is not replaced at level 1",
    "INSURER": "a health insurer covers millions of people and is not replaced",
    "NATIONALITY": "a nationality is not replaced",
    "CHARACTERISTIC": "a characteristic such as sex, blood group or religion is not an identifier and stays",
}
GROUPS = {
    "Names": {"NAME_PATIENT", "NAME_DOCTOR", "NAME_RELATIVE", "NAME_EXT", "NAME_USERNAME"},
    "IDs and contact details": {"ID", "CONTACT_PHONE", "CONTACT_FAX", "CONTACT_EMAIL", "CONTACT_URL"},
    "Addresses": {"LOCATION_STREET", "LOCATION_ZIP", "LOCATION_CITY", "LOCATION_COORDINATE"},
    "Birth dates": {"DATE_BIRTH"},
    "Hospitals and organisations": {"LOCATION_HOSPITAL", "LOCATION_ORGANIZATION"},
}


SPARCLING = {
    "STAFF_NAME": "NAME_DOCTOR", "PATIENT_NAME": "NAME_PATIENT", "RELATIVE_NAME": "NAME_RELATIVE",
    "OTHER_PERSON_NAME": "NAME_EXT", "INSTITUTION": "LOCATION_HOSPITAL", "EMPLOYER": "LOCATION_ORGANIZATION",
    "INSURER": "INSURER", "CITY": "LOCATION_CITY", "ADDRESS": "LOCATION_STREET", "ZIP": "LOCATION_ZIP",
    "PHONE": "CONTACT_PHONE", "FAX": "CONTACT_FAX", "EMAIL": "CONTACT_EMAIL", "URL": "CONTACT_URL",
    "ID_CASE": "ID", "ID_INSURANCE": "ID", "ID_OTHER": "ID", "ID_PATIENT": "ID", "DATE_BIRTH": "DATE_BIRTH",
    "DATE_ADMISSION": "DATE", "DATE_DISCHARGE": "DATE", "DATE_OTHER": "DATE", "AGE": "AGE",
    "PROFESSION": "PROFESSION", "NATIONALITY": "NATIONALITY", "EPONYM": "TRAP", "LOOKALIKE": "TRAP", "NONPII_ID": "TRAP",
}
_NEMOTRON_IDS = (
    "medical_record_number health_plan_beneficiary_number certificate_license_number employee_id national_id ssn "
    "unique_id tax_id customer_id account_number license_plate device_identifier biometric_identifier "
    "credit_debit_card swift_bic bank_routing_number mac_address ipv4 api_key user_name pin cvv password http_cookie"
).split()
NEMOTRON = {
    **{k: "ID" for k in _NEMOTRON_IDS}, "first_name": "NAME_PATIENT", "last_name": "NAME_PATIENT",
    "email": "CONTACT_EMAIL", "phone_number": "CONTACT_PHONE", "fax_number": "CONTACT_FAX", "url": "CONTACT_URL",
    "street_address": "LOCATION_STREET", "city": "LOCATION_CITY", "postcode": "LOCATION_ZIP",
    "coordinate": "LOCATION_COORDINATE", "county": "LOCATION_COUNTY", "state": "LOCATION_STATE",
    "country": "LOCATION_COUNTRY", "company_name": "LOCATION_ORGANIZATION", "date_of_birth": "DATE_BIRTH",
    "date": "DATE", "date_time": "DATE", "time": "DATE", "age": "AGE", "occupation": "PROFESSION",
    **{k: "CHARACTERISTIC" for k in ("blood_type gender race_ethnicity employment_status language education_level "
                                     "religious_belief sexuality political_view").split()},
}


def half(doc_id: str) -> str:
    """A fixed split: the same document is always in the same half."""
    return "dev" if hashlib.sha1(doc_id.encode()).digest()[0] % 2 == 0 else "test"


def load_jsonl(path: Path, split: str, limit: int | None) -> list[tuple[str, str, list[tuple[int, int, str]]]]:
    docs = []
    seen: Counter = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        doc_id = str(d.get("doc_id") or d.get("uid"))
        if split != "all" and half(doc_id) != split:
            continue
        if "negatives" in d:  # SPARCLING-DE
            marks = [(s["start"], s["end"], SPARCLING.get(s["label"], s["label"])) for s in d["spans"] + d["negatives"]]
        else:  # Nemotron-PII
            spans = d["spans"] if isinstance(d["spans"], list) else json.loads(d["spans"])
            marks = [(s["start"], s["end"], NEMOTRON.get(s["label"], s["label"])) for s in spans]
        name = re.sub(r"\W", "_", doc_id)
        seen[name] += 1  # Nemotron-PII lists every id twice, with different texts: each gets its own file
        docs.append((name if seen[name] == 1 else f"{name}_{seen[name]}", d["text"], marks))
    docs.sort(key=lambda d: hashlib.sha1(d[0].encode()).hexdigest())
    return docs[:limit] if limit else docs


def load(folder: Path) -> list[tuple[str, str, list[tuple[int, int, str]]]]:
    if folder.suffix == ".jsonl":
        return load_jsonl(folder, ARGS.split, ARGS.limit)
    if folder.is_file():  # MultiGraSCCo: one file per language, a list of {filename, text, entities}
        docs = []
        for doc in json.loads(folder.read_text(encoding="utf-8")):
            spans = [(int(e["start"]), int(e["end"]), e["type"]) for e in doc["entities"]]
            docs.append((doc["filename"].replace(".txt_phi.json", ""), doc["text"], spans))
        return docs
    docs = []
    for path in sorted(folder.glob("*_phi.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        text, spans = None, []
        for fs in data["%FEATURE_STRUCTURES"]:
            if fs.get("%TYPE") == "uima.cas.Sofa":
                text = fs["sofaString"]
            elif fs.get("%TYPE") == "webanno.custom.PHI" and "kind" in fs:
                spans.append((int(fs.get("begin", 0)), int(fs["end"]), fs["kind"]))
        if text is not None:
            docs.append((path.name.replace(".txt_phi.json", ""), text, spans))
    return docs


WORD = re.compile(r"\w+|[^\w\s]")


def changed_chars(before: str, after: str) -> list[bool]:
    """For each character of the original: was it replaced in the copy? Compared word by word, so that a code such as
    PERSON_0001 never counts as keeping a letter of the name it replaced."""
    changed = [False] * len(before)
    old = [(m.group(), m.start(), m.end()) for m in WORD.finditer(before)]
    new = [m.group() for m in WORD.finditer(after)]
    matcher = difflib.SequenceMatcher(None, [w for w, _, _ in old], new, autojunk=False)
    for tag, i1, i2, _, _ in matcher.get_opcodes():
        if tag != "equal":
            for _, start, end in old[i1:i2]:
                for i in range(start, end):
                    changed[i] = True
    return changed


def judge(text: str, changed: list[bool], begin: int, end: int) -> str:
    """'all', 'part' or 'none' of the letters and digits of a marked identifier were replaced."""
    marks = [changed[i] for i in range(begin, end) if text[i].isalnum()]
    if not marks:
        return "all"
    hit = sum(marks)
    return "all" if hit == len(marks) else "part" if hit else "none"


def run(docs, use_ai: bool, level: int) -> dict:
    work = Path(tempfile.mkdtemp(prefix="privatier_grascco_"))
    try:
        source = work / "Letters"
        source.mkdir()
        for name, text, _ in docs:
            (source / f"{name}.txt").write_text(text, encoding="utf-8")
        output, keys = work / "Letters_copy", work / "Letters_key"
        summary = anonymize_folder(source, PASSWORD, output_dir=output, work_dir=keys, use_ai=use_ai, level=level)
        per_kind: dict[str, Counter] = defaultdict(Counter)
        extra_words = words = 0
        missing = []
        misses = []
        for name, text, spans in docs:
            path = output / f"{name}.txt"
            if not path.is_file():
                missing.append(name)
                continue
            changed = changed_chars(text, path.read_text(encoding="utf-8"))
            marked = [False] * len(text)
            for begin, end, kind in spans:
                verdict = judge(text, changed, begin, end)
                per_kind[kind][verdict] += 1
                if verdict != "all" and kind in REPLACED_AT_LEVEL_1:
                    around = text[max(0, begin - 40):begin] + "[[" + text[begin:end] + "]]" + text[end:end + 25]
                    misses.append(f"{kind}\t{verdict}\t{name}\t" + around.replace("\n", " / "))
                for i in range(begin, end):
                    marked[i] = True
            for m in re.finditer(r"\w+", text):
                if any(marked[m.start():m.end()]):
                    continue
                words += 1
                if any(changed[m.start():m.end()]):
                    extra_words += 1
                    misses.append(f"EXTRA\t-\t{name}\t" + (text[max(0, m.start() - 30):m.start()] + "[[" + m.group()
                                  + "]]" + text[m.end():m.end() + 20]).replace("\n", " / "))
        restored_same = None
        if level <= 2:
            results = work / "Results"
            shutil.copytree(output, results)
            restore_folder(results, keys / KEY_FILE, PASSWORD, output_dir=work / "Results_restored")
            restored_same = sum(
                1 for name, text, _ in docs
                if (work / "Results_restored" / f"{name}.txt").is_file()
                and (work / "Results_restored" / f"{name}.txt").read_text(encoding="utf-8") == text
            )
        return {"per_kind": per_kind, "extra_words": extra_words, "words": words, "missing": missing,
                "misses": misses, "errors": len(summary.errors), "restored_same": restored_same, "used_ai": summary.used_ai if hasattr(summary, "used_ai") else use_ai}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def pct(a: int, b: int) -> str:
    return f"{100 * a / b:.1f}%" if b else "–"


def report(result: dict, docs: list, use_ai: bool, level: int) -> None:
    per_kind = result["per_kind"]
    print(f"\n{len(docs)} letters, {sum(len(s) for _, _, s in docs)} marked identifiers. "
          f"Level {level}, local AI {'on' if use_ai else 'off'}.")
    if result["missing"] or result["errors"]:
        print(f"  letters not in the copy: {len(result['missing'])}, errors: {result['errors']}")
    print("\nReplaced at level 1 by design (recall: share fully replaced):")
    print(f"  {'kind':24}{'marked':>8}{'fully':>9}{'partly':>9}{'missed':>9}")
    total = Counter()
    for kind in sorted(REPLACED_AT_LEVEL_1, key=lambda k: -sum(per_kind[k].values())):
        c = per_kind.get(kind)
        if not c:
            continue
        n = sum(c.values())
        total.update(c)
        print(f"  {kind:24}{n:>8}{pct(c['all'], n):>9}{pct(c['part'], n):>9}{pct(c['none'], n):>9}")
    n = sum(total.values())
    print(f"  {'ALL OF THESE':24}{n:>8}{pct(total['all'], n):>9}{pct(total['part'], n):>9}{pct(total['none'], n):>9}")
    print("\n  by group:")
    for group, kinds in GROUPS.items():
        c = Counter()
        for k in kinds:
            c.update(per_kind.get(k, Counter()))
        m = sum(c.values())
        if m:
            print(f"  {group:30}{m:>6}  fully {pct(c['all'], m):>7}  at least partly {pct(c['all'] + c['part'], m):>7}")
    trap = per_kind.get("TRAP")
    if trap:
        m = sum(trap.values())
        print(f"\nLook-alikes that must stay (eponyms, drug names, non-personal numbers): {m}, wrongly changed "
              f"{pct(trap['all'] + trap['part'], m)}")
    print("\nKept on purpose at this level (changed only where another rule applies, such as a birth date):")
    for kind, why in KEPT_BY_DESIGN.items():
        c = per_kind.get(kind)
        if c:
            m = sum(c.values())
            print(f"  {kind:18}{m:>6}  changed {pct(c['all'] + c['part'], m):>7}   ({why})")
    print(f"\nWords replaced that nobody marked: {result['extra_words']} of {result['words']} "
          f"({pct(result['extra_words'], result['words'])})")
    if result["restored_same"] is not None:
        print(f"Restoring gives back the original letter exactly: {result['restored_same']} of {len(docs)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ai", action="store_true", help="use the local AI model as the app does by default")
    parser.add_argument("--level", type=int, default=1)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all", help="for the held-out sets")
    parser.add_argument("--limit", type=int, help="measure only this many letters (a fixed choice)")
    parser.add_argument("--misses", type=Path, help="write the missed identifiers with context to this file "
                        "(only for public made-up data sets such as GraSCCo, never for real data)")
    args = parser.parse_args()
    global ARGS
    ARGS = args
    docs = load(args.folder)
    if not docs:
        sys.exit("No *_phi.json files found.")
    result = run(docs, args.ai, args.level)
    report(result, docs, args.ai, args.level)
    if args.misses:
        args.misses.write_text("\n".join(sorted(result["misses"])) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
