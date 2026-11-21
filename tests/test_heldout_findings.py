"""What the held-out data sets (FEBRL, Mainzelliste, Splink, SPARCLING-DE, Nemotron-PII, GraSCCo) found. Made-up data."""

import shutil

import pytest

from privatier.detect.patterns import PatternDetector
from privatier.engine import KEY_FILE, anonymize_folder, restore_folder

PASSWORD = "a test password"


def found(text: str) -> set[tuple[str, str]]:
    return {(s.entity_type, s.text) for s in PatternDetector().detect(text)}


def round_trip(tmp_path, name: str, content: bytes) -> tuple[bytes, bytes]:
    source = tmp_path / "Study"
    source.mkdir()
    (source / name).write_bytes(content)
    out, keys = tmp_path / "copy", tmp_path / "key"
    anonymize_folder(source, PASSWORD, output_dir=out, work_dir=keys, level=1)
    results = tmp_path / "results"
    shutil.copytree(out, results)
    restore_folder(results, keys / KEY_FILE, PASSWORD, output_dir=tmp_path / "restored")
    return (out / name).read_bytes(), (tmp_path / "restored" / name).read_bytes()


def test_compact_birth_dates_become_the_year_and_come_back(tmp_path):
    rows = "given_name,surname,date_of_birth,soc_sec_id\nmia,green,19560409,1804974\n,,19250804,1323712\n"
    copy, back = round_trip(tmp_path, "people.csv", rows.encode())
    assert b"1956" in copy and b"19560409" not in copy and b"19250804" not in copy
    assert back == rows.encode(), "also the row without a name, through its ID code"


def test_birth_dates_one_year_apart_only_by_day_still_come_back(tmp_path):
    # the same email in rows without a name, birth dates differing in day and month only (a typing error)
    rows = ("first_name,surname,dob,email\n,,2001-08-19,ia@example.org\nIa,Wilk,2001-09-18,ia@example.org\n"
            ",,2001-09-18,ia@example.org\n")
    _, back = round_trip(tmp_path, "people.csv", rows.encode())
    assert back == rows.encode()


def test_split_birth_day_and_month_columns_are_replaced(tmp_path):
    rows = "vorname,nachname,geburtstag,geburtsmonat,geburtsjahr\nRuth,Bauer,03,08,1971\n"
    copy, back = round_trip(tmp_path, "people.csv", rows.encode())
    line = copy.decode().splitlines()[1].split(",")
    assert line[2] != "03" and line[3] != "08" and line[4] == "1971"
    assert back == rows.encode()


@pytest.mark.parametrize("content", [
    b"name,score\r\nAnna Berger,1\r\n",  # Windows line endings
    b"name;score\nAnna Berger;1",  # no line break at the end
    b'"name","score"\n"Anna Berger","1"\n',  # quotes around every field
])
def test_a_csv_file_keeps_its_layout(tmp_path, content):
    copy, back = round_trip(tmp_path, "t.csv", content)
    assert b"Anna" not in copy
    assert back == content


def test_a_value_that_looks_like_a_code_is_still_replaced(tmp_path):
    rows = "surname,address_2\nGreen,location 6656\n"
    copy, _ = round_trip(tmp_path, "people.csv", rows.encode())
    assert b"location 6656" not in copy


def test_markdown_bold_is_not_a_birth_star():
    assert not any(t == "PERSON" for t, _ in found("1. **Blood Typing**: the first step\n2. **Donor Selection**: next"))


def test_a_medicine_with_its_dose_is_not_a_name(tmp_path):
    text = "Begleitend erhielt der Patient Magnesiumoxid 300 mg abends.\n- Magnesiumoxid 300 mg (0-0-1)\n"
    copy, _ = round_trip(tmp_path, "brief.txt", text.encode())
    assert copy.decode().count("Magnesiumoxid") == 2


def test_headings_are_not_names_and_surnames_are_kept_whole():
    assert not any(t == "PERSON" for t, _ in found("**Patient Demographics**\nFamily Medical History:\n"))
    assert ("PERSON", "Catherine Edwards") in found("Name: Catherine Edwards, Medical Group")
    assert ("PERSON", "Enikő Sousa") in found("Die stationäre Aufnahme von Enikő Sousa, geb. 12.03.1950")


@pytest.mark.parametrize("text, value", [
    ("E-Nr.: 17217277: NE Oberbauch", "17217277"),
    ("Betriebsstättennummer (BSNR): 441398516 /", "441398516"),
    ("LANR Zuweiser: 498568898 /", "498568898"),
    ("Histologie (H25440/51): kein Tumor", "H25440/51"),
    ("His certificate license number is 78520346.", "78520346"),
    ("- **Biometric Identifier**: BIO-7458213690\n", "BIO-7458213690"),
    ("The MAC address 73:0A:3F:1E:4C:67 was", "73:0A:3F:1E:4C:67"),
    ("Web: www.klinik-beispiel.de / Patient", "www.klinik-beispiel.de"),
])
def test_labelled_numbers_and_addresses_on_the_web_are_ids(text, value):
    assert ("ID", value) in found(text)


@pytest.mark.parametrize("text", ["im Fall 2 wurde", "number of patients was 42", "Blutdruck 120/80 mmHg", "ICD code is I10"])
def test_ordinary_numbers_stay(text):
    assert not found(text)


@pytest.mark.parametrize("text, kind, value", [
    ("Claudia Dupuytren\nAm Hasenstall\n20223 Klein Haasbeck\n", "ADDRESS", "Am Hasenstall"),
    ("Kaiserstrße 33\nA-9011 Neustadt\n", "LOCATION", "A-9011 Neustadt"),
    ("Wohnanschrift: Am Hafen 153, 33609 Bielefeld", "ADDRESS", "Am Hafen 153"),
    ("Liberty Avenue 55, 02115 Boston\n", "ADDRESS", "Liberty Avenue 55"),
    ("Herr K. zunehmend verwirrt", "PERSON", "K."),
    ("Frau CHRIST, Charlotte, Fall-Nr. 6733340001", "PERSON", "CHRIST, Charlotte"),
    ("Mit kollegialen Grüßen\n\nStrauß\nStationsarzt\n\nKiefer\nOberärztin\n", "PERSON", "Kiefer"),
    ("nach Einweisung durch G. Zorn. Grund", "PERSON", "G. Zorn"),
])
def test_addresses_and_names_with_a_clear_shape(text, kind, value):
    assert (kind, value) in found(text)


def test_a_place_inside_a_medical_term_is_not_a_place():
    from privatier.detect.stopwords import is_ordinary_use

    assert is_ordinary_use("Mainz", "mittels ", "-Pouch nach")
    assert is_ordinary_use("Parkinson", "V.a. Morbus ", " (Ruhetremor")
    assert not is_ordinary_use("Berger", "Frau ", "-Müller kam")



def test_part_of_a_longer_number_is_not_replaced_on_its_own():
    from privatier.detect.base import Span
    from privatier.transform import _cuts_through_a_word

    text = "Roberto's doctor is ENG-MD-20245137. Seen at Müllers. ECV12.3.2015 ok"
    cut = text.index("20245")
    assert _cuts_through_a_word(text, Span(cut, cut + 5, "LOCATION", "20245", "ner"))
    name = text.index("Müller")
    assert not _cuts_through_a_word(text, Span(name, name + 6, "PERSON", "Müller", "ner")), "a genitive s may follow"
    date = text.index("12.3.2015")
    assert not _cuts_through_a_word(text, Span(date, date + 9, "DATE", "12.3.2015", "pattern"))
