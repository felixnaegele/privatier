"""Columns whose header points the wrong way, settled by their values (settle.py). Made-up data only."""

import csv
from pathlib import Path

from privatier.engine import KEY_FILE, anonymize_folder, restore_folder
from privatier.settle import NOT_PERSONAL, settle_table

PASSWORD = "a test password"


def write_csv(path: Path, rows: list[list]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)


def read_csv(path: Path) -> list[list]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


UUIDS = [f"{i:08x}-1111-4222-8333-{i:012x}" for i in range(1, 9)]


def test_a_patient_column_of_ids_is_an_id_column():
    rows = [[u, "Asthma"] for u in UUIDS]
    assert settle_table(["Patient", "Diagnosis"], {}, rows) == {0: "ID"}


def test_names_with_a_digit_stay_names():
    rows = [[f"Eduardo{i}81", "x"] for i in range(8)]
    assert settle_table(["Last", "Note"], {}, rows) == {}


def test_a_code_many_patients_share_is_not_a_patient_code():
    rows = [[UUIDS[i % 8], "40055000" if i % 2 else "444814009"] for i in range(16)]
    assert settle_table(["PATIENT", "CODE"], {}, rows) == {0: "ID", 1: NOT_PERSONAL}


def test_a_code_that_belongs_to_one_patient_stays_a_patient_code():
    rows = [[UUIDS[i % 8], f"P{i % 8:03d}"] for i in range(16)]
    assert settle_table(["PATIENT", "Code"], {}, rows) == {0: "ID"}


def test_a_code_with_nothing_else_to_compare_stays_as_the_header_says():
    rows = [["40055000"] for _ in range(8)]
    assert settle_table(["Code"], {}, rows) == {}


def test_exact_coordinates_are_a_home_location_and_other_lat_columns_are_not():
    coords = [[f"42.{i}61234", f"-71.{i}52345"] for i in range(8)]
    assert settle_table(["LAT", "LON"], {}, coords) == {0: "ADDRESS", 1: "ADDRESS"}
    sides = [["1", "0"] for _ in range(8)]  # "lat" as laterality
    assert settle_table(["lat", "lon"], {}, sides) == {}


def test_two_tables_end_to_end(tmp_path):
    source = tmp_path / "Study"
    source.mkdir()
    people = [["Id", "FIRST", "LAST", "BIRTHDATE", "LAT", "LON", "EXPENSES"]]
    for i, u in enumerate(UUIDS):
        people.append([u, f"Vorname{i}x", f"Nachname{i}y", f"19{60 + i}-03-1{i}", f"42.{i}61234", f"-71.{i}52345",
                       f"{123456 + i}.78"])
    conditions = [["START", "PATIENT", "ENCOUNTER", "CODE"]]
    for i in range(16):
        conditions.append([f"2010-01-{10 + i}", UUIDS[i % 8], f"aaaa{i:04d}-0761-4751-9414-f048bcf63fd0",
                           "40055000" if i % 2 else "444814009"])
    write_csv(source / "patients.csv", people)
    write_csv(source / "conditions.csv", conditions)
    out, keys = tmp_path / "copy", tmp_path / "key"
    anonymize_folder(source, PASSWORD, output_dir=out, work_dir=keys, level=1)
    p, c = read_csv(out / "patients.csv"), read_csv(out / "conditions.csv")
    code_of = {before[0]: after[0] for before, after in zip(people[1:], p[1:])}
    for before, after in zip(people[1:], p[1:]):
        assert after[0] != before[0] and after[1] != before[1] and after[2] != before[2]
        assert after[3] == before[3][:4]  # the birth date becomes the year
        assert after[4] != before[4] and after[5] != before[5]  # the home location is replaced
        assert after[6] == before[6]  # a measurement stays exactly as it is
    for before, after in zip(conditions[1:], c[1:]):
        assert after[1] == code_of[before[1]]  # one patient, one code, in both tables
        assert after[0] == before[0] and after[2] == before[2] and after[3] == before[3]
    results = tmp_path / "results"
    results.mkdir()
    for name in ("patients.csv", "conditions.csv"):
        (results / name).write_bytes((out / name).read_bytes())
    restore_folder(results, keys / KEY_FILE, PASSWORD, output_dir=tmp_path / "restored")
    assert read_csv(tmp_path / "restored" / "patients.csv") == people
    assert read_csv(tmp_path / "restored" / "conditions.csv") == conditions
