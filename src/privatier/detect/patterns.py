"""Rule-based detection (German + English).

These rules are predictable and auditable: the same input always gives the
same result, and every rule is readable below. They catch things with a
recognisable shape (emails, phone numbers, dates, IBANs, insurance numbers,
labelled IDs, street addresses) and names that follow a title or a label
("Frau Dr. Schmidt", "Name: Müller, Max", "Mr. Smith").

Free-standing names without such a hint are the job of the local AI layer
(see gliner_detector.py) and of known-value propagation (engine.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .base import Span

# All Latin letters, not only German ones: patients are also called Şahin, Çelik or Łukasiewicz.
_LATIN = [chr(c) for c in range(0xC0, 0x250)]
_UP = "A-Z" + "".join(c for c in _LATIN if c.isupper())
_LOW = "a-z" + "".join(c for c in _LATIN if c.islower())
NAME_WORD = rf"(?:[{_UP}]'(?=[{_UP}]))?[{_UP}][{_LOW}]+(?:[{_UP}][{_LOW}]+)?(?:-[{_UP}][{_LOW}]+)?"
_PARTICLES = r"(?:von\s+und\s+zu|von|van|de|del|der|den|zu|zur|ten|ter|dos|da)"
NAME_SEQ = rf"(?:(?<!\w){_PARTICLES}\s+(?:{_PARTICLES}\s+)?)?{NAME_WORD}(?:\s+(?:{_PARTICLES}\s+(?:{_PARTICLES}\s+)?)?{NAME_WORD}){{0,2}}"

NAME_SEQ_LINE = NAME_SEQ.replace(r"\s+", r"[ \t]+")  # the same, but never across a line break

_MONTHS = (
    "januar|january|jan|februar|february|feb|märz|maerz|march|mär|mar|april|apr|"
    "mai|may|juni|june|jun|juli|july|jul|august|aug|september|sept|sep|"
    "oktober|october|okt|oct|november|nov|dezember|december|dez|dec"
)

# Words that commonly follow a title but are not names ("Patient Data").
_NOT_NAMES = {
    "Name", "Namen", "Data", "Daten", "Nummer", "Number", "Record", "Akte",
    "Information", "Informationen", "Status", "Alter", "Age", "Gruppe", "Group",
    # "Frau Schmidts Morbus Crohn", "Herr Müllers Ehefrau": where a name ends
    "Morbus", "Syndrom", "Diagnose", "Diagnosen", "Befund", "Therapie", "Station", "Zimmer", "Klinik",
    "Pat", "Patient", "Patientin", "Patienten", "Proband", "Probandin", "Kollege", "Kollegin", "Doktor",
    "Ehefrau", "Ehemann", "Ehegatte", "Ehegattin", "Tochter", "Sohn", "Mutter", "Vater", "Bruder", "Schwester",
    "Enkel", "Enkelin", "Familie", "Betreuer", "Betreuerin", "Partner", "Partnerin", "Angehörige", "Angehöriger",
    "Rücksprache", "Rückruf", "Termin", "Kontrolle", "Nach", "Am", "Seit", "Bei", "Wegen",
    "Lebensgefährte", "Lebensgefährtin", "Mann", "Onkel", "Tante", "Neffe", "Nichte", "Dolmetscher", "Dolmetscherin",
    "Son", "Daughter", "Wife", "Husband", "Mother", "Father", "Brother", "Sister", "Family", "Guardian", "Caregiver",
    "Interpreter", "Physician", "Surgeon", "Dear", "Mr", "Mrs", "Ms", "Miss", "Dr", "Prof", "He", "She", "They", "The", "This", "We", "Disease",
    "Syndrome", "Diagnosis", "Treatment", "Discharge", "Admission", "Follow", "Contact", "Date",
    "Frau", "Herr", "Herrn", "Sie", "Er", "Die", "Der", "Das", "Ich", "Wir", "Betr", "Betreff",
}
_RELATIVES = (
    r"Sohn|Tochter|Ehefrau|Ehemann|Ehegatte|Ehegattin|Mann|Partner(?:in)?|Lebensgefährt(?:e|in)|Mutter|Vater|Bruder|"
    r"Schwester|Enkel(?:in)?|Onkel|Tante|Neffe|Nichte|Betreuer(?:in)?|Dolmetscher(?:in)?|Familie|"
    r"[Ss]on|[Dd]aughter|[Ww]ife|[Hh]usband|[Pp]artner|[Mm]other|[Ff]ather|[Bb]rother|[Ss]ister|[Gg]randson|"
    r"[Gg]randdaughter|[Nn]ephew|[Nn]iece|[Uu]ncle|[Aa]unt|[Gg]uardian|[Cc]aregiver|[Ii]nterpreter|[Ff]amily"
)
_COLLEAGUES = (
    r"Kollegin|Kollege|Oberarzt|Oberärztin|Chefarzt|Chefärztin|Assistenzarzt|Assistenzärztin|Hausarzt|Hausärztin|"
    r"[Cc]onsultant|[Aa]ttending|[Ss]urgeon|[Rr]egistrar|[Nn]urse|GP"
)
_FIRM = r"GmbH|mbH|AG|KG|OHG|UG|e\.\s?V\.|Gbr|GbR"
_INSTITUTION = (
    r"(?:(?:Städt\.|Städtisches|Kreis|Ev\.|Evangelisches|Kath\.|Katholisches)\s+)?"
    r"(?:[A-ZÄÖÜ][a-zäöüß]*(?:klinikum|krankenhaus|klinik|krankenanstalt(?:en)?(?:verbund)?|spital)|"
    r"Klinikum|Universitätsklinikum|Uniklinikum|Krankenhaus|Klinik\s+am|Klinik|Praxis|Pflegeheim|Seniorenheim|Hospital|"
    r"Spital|Universität|Hochschule|UNIKLINIK|KLINIKUM|KRANKENHAUS|UNIVERSITÄTSKLINIKUM)"
)
_INITIALS = rf"(?:[{_UP}]\.\s*)*"
_CAPS_WORD = rf"[{_UP}][{_UP}]{{2,}}(?:-[{_UP}][{_UP}]+)?"  # a surname written in capitals: JOUBERT, CHRIST
# A name after a title: initials and words, a surname in capitals ("CHRIST, Charlotte"), or initials alone ("Herr K.")
_TITLED_NAME = (
    rf"{_INITIALS}{NAME_SEQ}(?:\s+{_CAPS_WORD}(?![\w-]))?|{_CAPS_WORD}(?:,\s+{NAME_WORD})?(?![\w-])"
    rf"|{_INITIALS}{_CAPS_WORD}(?![\w-])|[{_UP}]\.(?=[\s,;)]|$)"
)
_ACADEMIC = (
    r"(?:(?<![\w-])Univ\.?-?\s?Prof\.|Ao\.\s?Univ\.?-?\s?Prof\.|(?<![\w-])(?:Prof\.|PD|Priv\.-?Doz\.|Doz\.|D?Dr\.|Dr(?=\s))|"
    r"(?<=Dr\.)\s?(?:med|mult|rer\.\s?nat|phil|dent|univ|vet|habil|sc|h\.\s?c)\.?(?:\s?univ(?:er)?\.)?|"
    r"(?<=\s)(?:med|mult|univ)\.|(?<![\w-])(?:Dipl\.-?\s?[\w-]+\.?|M\.\s?Sc\.|B\.\s?Sc\.|MBA|MD|M\.D\.|PhD|Ph\.D\.)(?!\w))"
)
_CITY = rf"{NAME_WORD}(?:(?:[ \t]+|-)(?:im|am|an\s+der|ob\s+der|bei|in|on|upon|St\.|{NAME_WORD})){{0,3}}"
_POSTCODE = r"(?:(?:[A-Z]{1,2}-|[A-Z]{2}\s)\d{4,5}|\d{5}|(?!19\d\d|20\d\d)\d{4})"
_STREET_SUFFIX_DE = r"stra?ße|strasse|str\.|weg|gasse|platz|allee|ring|damm|kamp|ufer|markt|steig|stieg|pfad|chaussee|zeile|kai|graben|wall|winkel|promenade|anger|gürtel|lände"
_STREET_SUFFIX_EN = r"Street|St\.|Avenue|Ave\.?|Road|Rd\.|Lane|Ln\.|Drive|Dr\.|Boulevard|Blvd\.?|Court|Ct\.|Way|Terrace|Place|Pl\.|Square|Circle|Highway|Parkway|Plaza|Row|Hollow|Hill"


# The role line of a signature ends there, or names a department: "Oberärztin", "Stationsarzt Kardiologie"
_ROLE_LINE_END = r"(?=[ \t]*(?:\n|$|(?:der[ \t]+Klinik[ \t]+für[ \t]+)?[A-ZÄÖÜ][a-zäöü]*(?:logie|chirurgie|medizin|iatrie|ädie|kunde)\b))"
_WRAPPED_LINE = 60  # characters; shorter lines ended on purpose


@dataclass(frozen=True)
class Rule:
    name: str
    entity_type: str
    regex: re.Pattern[str]
    group: int = 0  # which regex group holds the sensitive part


def _r(pattern: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(pattern, flags)


RULES: list[Rule] = [
    # --- contact data -------------------------------------------------------
    Rule("email", "EMAIL", _r(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    Rule(
        "phone_international",
        "PHONE",
        _r(r"(?<![\w+])(?:\+|00)\d{1,3}[\s./-]?(?:\(0\)[\s./-]?)?(?:\(\d{1,5}\)|\d{1,5})(?:[\s./-]?\d{2,}){1,4}(?!\w)"),
    ),
    Rule(
        "phone_national_de",
        "PHONE",
        _r(r"(?<![\w.,])(?:\(0\d{2,5}\)\s?|0\d{2,5}[\s/-])\d{3,}(?:[\s-]?\d{2,})*(?!\w)"),
    ),
    Rule("phone_us", "PHONE", _r(r"(?<!\w)\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\w)")),
    Rule(
        "phone_labelled",
        "PHONE",
        _r(r"(?:Tel\.?|Telefon|Phone|Telephone|Telefax|Mobil|Mobile|Cell|Handy|Fax|Durchwahl|DW|Terminvereinbarung\s+unter|"
           r"erreichbar\s+unter|scheduling\s+at|reached\s+at|reach\s+(?:me|us|him|her|them)\s+at|call|[Ff]ax(?:ed)?|"
           r"contact(?:\s+(?:me|us|him|her|them))?\s+at)"
           r"(?:[ \t]*(?:[Nn]umber|[Nn]o\.?|-?[Nn]ummer|-?Nr\.?))?(?:\*\*)?[ \t]*(?:[:.]|is|at|of|to)?(?:\*\*)?[ \t]*"
           r"([+\d(][\d\s()/.-]{5,}\d(?:\s*(?:o\.|oder|or|bzw\.|/)\s*\d{2,5}(?![\d.]))?)"),
        group=1,
    ),
    # --- banking / insurance / national IDs --------------------------------
    Rule("iban", "IBAN", _r(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")),
    Rule("kvnr_de", "ID", _r(r"\b[A-Z]\d{9}\b")),  # German health insurance number
    Rule("nhs_uk", "ID", _r(r"(?:NHS(?:\s+(?:No\.?|Number))?\s*[:#]?\s*)(\d{3}[ -]?\d{3}[ -]?\d{4})\b"), group=1),
    Rule("case_number", "ID", _r(r"\b[A-Z]{1,4}-\d{4}-\d{3,}\b")),  # F-2024-00871
    Rule("svnr_de", "ID", _r(r"\b\d{2}\s?\d{6}\s?[A-Z]\s?\d{3}\b")),  # German social security no.
    Rule("ssn_us", "ID", _r(r"\b\d{3}-\d{2}-\d{4}\b")),
    Rule(
        "id_labelled",
        "ID",
        _r(
            r"(?:Fallnummer|Fall-?Nr\.?|Patienten-?(?:ID|Nr\.?|nummer)|Pat\.?-?(?:ID|Nr\.?)|MRN|"
            r"Patient\s+ID|Case\s+(?:No\.?|ID|number)|Aktenzeichen|Az\.|Versichertennummer|"
            r"Versicherten-?Nr\.?|Record\s+(?:No\.?|number)|Probanden-?(?:ID|Nr\.?)|"
            r"Personalausweis(?:-?Nr\.?|nummer)?|Ausweis(?:-?Nr\.?|nummer)?|Reisepass(?:-?Nr\.?|nummer)?|"
            r"Hospital\s+(?:No\.?|Number|ID)|Patient\s+(?:No\.?|Number)|Passport(?:\s+(?:No\.?|Number))?|SSN|MRN\.?|"
            r"Fall(?:zahl|-?Zahl)?|PIZ|PID|E-?Nr\.?|Einsende-?(?:nummer|Nr\.?)|Eingangs-?(?:nummer|Nr\.?)|"
            r"H-?Nr\.?|Histo(?:logie)?-?Nr\.?|Befund-?(?:nummer|Nr\.?)|Auftrags-?(?:nummer|Nr\.?)|Labor-?(?:nummer|Nr\.?)|"
            r"Proben-?(?:nummer|Nr\.?)|Aufnahme-?(?:nummer|Nr\.?)|KIS-?Nr\.?|SV-?(?:Nr\.?|Nummer)?|SVNR|"
            r"Sozialversicherungs-?(?:nummer|Nr\.?)|Versicherungs-?(?:nummer|Nr\.?)|"
            r"[Cc]ase\s+[Nn]umber|[Cc]hart\s+(?:[Nn]o\.?|[Nn]umber)|Patient\s+(?:ID|Identification)\s+Number|"
            r"Accession\s+(?:[Nn]o\.?|[Nn]umber)|Specimen\s+(?:[Nn]o\.?|ID|[Nn]umber)|Lab\s+(?:[Nn]o\.?|[Nn]umber)|"
            r"Encounter\s+(?:[Nn]o\.?|ID))"
            r"(?:\*\*)?\s*[:#.]?(?:\*\*)?\s*((?=[A-Za-z0-9/-]*\d)[A-Za-z0-9][A-Za-z0-9/-]{1,})"
        ),
        group=1,
    ),
    # Any label that says it is a number or an identifier: "license number is 78520346", "Medical Record Number:
    # 741359821", "PIN is 817832", "IK-Nr.: 407279552", "Betriebsstättennummer: 012411707", "LANR: 213377328".
    Rule(
        "id_labelled_generic",
        "ID",
        _r(
            r"(?:\b(?:[Nn]umber|[Ii]dentifier|ID|[Ii]d|No\.|PIN|[Pp]in|PIDD?|CVV(?:[ \t]+code)?|LANR|BSNR|IK|BIC|SWIFT|[Kk]ennzeichen)|"
            r"[A-Za-zÄÖÜäöüß.-]*(?:[Nn]ummer|[Nn]r\.?))"
            r"(?:[ \t]*\([^)\n]{1,30}\))?(?:[ \t]+[A-ZÄÖÜ][a-zäöü]+(?=[ \t]*:))?"
            r"(?:\*\*)?[ \t]*(?:is|of|:|#|=)?(?:\*\*)?[ \t]*(?:\*\*)?[ \t]*"
            r"((?=[A-Za-z0-9 /-]*?\d[A-Za-z0-9 /-]*?\d)[A-Z0-9][A-Za-z0-9]*(?:[ -/][A-Za-z0-9]+){0,6})(?=[\s.,;:)|*]|$)"
        ),
        group=1,
    ),
    Rule("mac_address", "ID", _r(r"(?<![\w:])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![\w:])")),
    Rule("prefixed_number", "ID", _r(r"(?<![\w-])[A-Z]{2,5}-\d{6,}(?![\w-])")),  # BIO-7495823165, MRN-3456721
    Rule("uuid", "ID", _r(r"(?<![\w-])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?![\w-])")),
    Rule("card_number", "ID", _r(r"(?<![\d-])\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{4}(?![\d-])")),
    Rule("url", "ID", _r(r"(?:(?:https?|ftp)://|www\.)[^\s<>()\[\]\"']+[^\s<>()\[\]\"'.,;:!?*]")),
    Rule("web_labelled", "ID", _r(r"(?:Web|Website|Internet|Homepage)[ \t]*:[ \t]*([\w.-]+\.[a-z]{2,6}(?:/[^\s]*)?)"), group=1),
    # Words that are also ordinary words ("im Fall 2", "Room 5 of the guide") count as a label only with a colon.
    Rule(
        "id_labelled_colon",
        "ID",
        _r(r"(?<!\w)(?:Fall|Zi\.?|Zimmer|Bett|Station|Case|Room|Bed|Ward|Unit|SV)[ \t]*:[ \t]*((?=[A-Za-z0-9/-]*\d)[A-Za-z0-9][A-Za-z0-9/-]*)"),
        group=1,
    ),
    # A ward written like a code: "Station A3", "Ward 4A", "auf PSY13" is left to the reader; a code needs the word
    Rule(
        "ward_code",
        "ID",
        _r(r"(?<!\w)(?:Station|Ward|Unit|Onkologie|Oncology\s+Ward|Intensiv|Stationsarzt|Stationsärztin)[ \t]+((?:[A-Z]{1,4}-?\d{1,3}[A-Z]?|\d{1,2}[A-Z]))(?!\w)"),
        group=1,
    ),
    Rule("specimen_number", "ID", _r(r"(?<![\w/.,])[A-Z]{0,2}\d{4,6}[a-z]?/(?:\d{2}|(?:19|20)\d{2})(?![\w/.,]\d?)")),
    # --- dates --------------------------------------------------------------
    Rule("date_numeric", "DATE", _r(r"(?<![\d.])(\d{1,2})[./-](\d{1,2})[./-](?:\d{4}|\d{2})(?![\d.]\d)")),
    # 12031948 or 19480312, e.g. in a folder name. A boundary may be "_".
    Rule(
        "date_compact",
        "DATE",
        _r(r"(?<![^\W_])(?:(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])(?:19|20)\d{2}|(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))(?![^\W_])"),
    ),
    Rule("date_iso", "DATE", _r(r"\b\d{4}-\d{2}-\d{2}\b")),
    Rule(
        "date_words_dmy",
        "DATE",
        _r(rf"\b(?:\d{{1,2}}\.?\s+)?(?:{_MONTHS})\.?\s+\d{{4}}\b", re.IGNORECASE),
    ),
    Rule(
        "date_words_mdy",
        "DATE",
        _r(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b", re.IGNORECASE),
    ),
    # --- addresses ----------------------------------------------------------
    Rule(
        "street_de",
        "ADDRESS",
        _r(
            rf"(?:(?:(?<=\n)|(?<=\A)|(?<=, )|(?<=/ )|(?<=[{_UP}]{{2}} ))[{_UP}][{_LOW}]+(?:er|e|es|en)\s+)?"
            rf"(?:(?:[{_UP}][{_LOW}]+-)*[{_UP}][{_LOW}]+[\s-](?:Straße|Strasse|Str\.|Weg|Gasse|Platz|Allee|Ring|Damm|Ufer|Markt|Kamp)"
            rf"|[{_UP}][{_LOW}-]*(?:{_STREET_SUFFIX_DE}))"
            rf"\s+\d{{1,4}}\s?[a-z]?\b(?:,?\s+(?:D-)?\d{{5}}\s+{NAME_WORD})?"
        ),
    ),
    Rule(
        "street_en",
        "ADDRESS",
        _r(
            r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s){1,3}(?:Street|St\.|Avenue|Ave\.?|Road|Rd\.|Lane|Ln\.|"
            r"Drive|Boulevard|Blvd\.?|Court|Ct\.|Way|Terrace|Place|Pl\.|Square|Circle|Highway|Parkway)\b"
        ),
    ),
    # European order in English letters: "Liberty Avenue 55", "East 68th Street 5", "Chelsea Main Street 22a"
    Rule(
        "street_en_number_after",
        "ADDRESS",
        _r(rf"\b(?:(?:East|West|North|South|Old|New|Upper|Lower)[ \t])?(?:[A-Z][a-z]+|\d+(?:st|nd|rd|th))[ \t](?:{_STREET_SUFFIX_EN})[ \t]+\d{{1,5}}(?:[ \t]?[A-Za-z]\b)?"),
    ),
    Rule("street_en_house_letter", "ADDRESS", _r(rf"\b\d{{1,5}}[a-z]\s+(?:[A-Z][a-z]+\s){{1,3}}(?:{_STREET_SUFFIX_EN})\b")),
    Rule(
        "street_preposition",
        "ADDRESS",
        _r(
            rf"(?<![\w-])(?:Am|An[ \t]+der|An[ \t]+den|Im|Zur|Zum|Auf[ \t]+dem|Auf[ \t]+der|In[ \t]+der|Hinter[ \t]+der|Unter[ \t]+den|Beim)"
            rf"[ \t]+(?:[{_UP}][{_LOW}]+[ \t]+){{0,2}}[{_UP}][{_LOW}-]+[ \t]+\d{{1,4}}[ \t]?[a-z]?\b(?=,?\s*{_POSTCODE}[ \t]+[{_UP}])"
        ),
    ),
    # The line right above a postcode and city in an address block: "Am Hasenstall", "Korekamp 15", "Rabbit Hollow"
    Rule(
        "street_line_above_postcode",
        "ADDRESS",
        _r(
            rf"^[ \t]*((?:(?:Am|An\s+der|Im|In\s+der|Auf\s+der|Zum|Zur|Hinter\s+der|Unter\s+den)\s+{NAME_WORD}(?:\s+\d{{1,4}}\s?[a-z]?)?"
            rf"|{NAME_WORD}(?:\s+{NAME_WORD}){{0,2}}\s+\d{{1,4}}\s?[a-zA-Z]?|{NAME_WORD}\s+{NAME_WORD}))[ \t,]*\n[ \t]*{_POSTCODE}\s+[{_UP}]",
            re.MULTILINE,
        ),
        group=1,
    ),
    Rule(
        "street_without_number",
        "ADDRESS",
        _r(rf"(?<![\w-])[{_UP}][{_LOW}-]*(?:straße|strasse)\b|\b[{_UP}][{_LOW}]+[\s-](?:Straße|Strasse)\b"),
    ),
    Rule(
        "us_city_state_zip",
        "ADDRESS",
        _r(rf"(?:{NAME_WORD}\s+){{0,2}}{NAME_WORD},\s+[A-Z]{{2}}\s+\d{{5}}(?:-\d{{4}})?\b"),
    ),
    Rule("uk_postcode", "LOCATION", _r(r"\b[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}\b")),
    Rule(
        "postcode_labelled_en",
        "LOCATION",
        _r(r"(?:[Pp]ost(?:al)?\s?[Cc]ode|ZIP(?:\s?[Cc]ode)?|Zip(?:\s?[Cc]ode)?|Postleitzahl)(?:\*\*)?[ \t]*(?::|is)?(?:\*\*)?\s*"
           r"([A-Z]{0,2}-?\d{4,5}(?:-\d{4})?|[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2})\b"),
        group=1,
    ),
    Rule("postcode_labelled", "LOCATION", _r(rf"(?:PLZ|D-)\s*:?\s*(\d{{5}}(?:\s+{NAME_WORD})?)"), group=1),
    # --- names with a clear hint -------------------------------------------
    Rule(
        "name_after_title",
        "PERSON",
        _r(
            r"(?<!\w)(?:Herrn?|Frau|Hr\.|Fr\.|Mr\.?|Mrs\.?|Ms\.?|Miss)"
            rf"(?:\s*{_ACADEMIC})*\s+"
            rf"({_TITLED_NAME})"
        ),
        group=1,
    ),
    Rule(
        "name_after_patient",
        "PERSON",
        _r(rf"(?<!\w)(?:Patientin|Patient|Pat\.)(?:\s*{_ACADEMIC})*\s+({_INITIALS}{NAME_SEQ}|[{_UP}]\.(?=[ \t]+[{_LOW}]))"),
        group=1,
    ),
    Rule(
        "name_after_academic_title",
        "PERSON",
        _r(rf"(?<![\w.-])(?:Dr\.|Dr(?=\s+med)|Prof\.|PD|Doz\.|Dipl\.-?\s?[\w-]+\.?|M\.\s?Sc\.|B\.\s?Sc\.)(?:\s*{_ACADEMIC})*\s+({_TITLED_NAME})"),
        group=1,
    ),
    Rule(
        "name_before_title",
        "PERSON",
        _r(rf"(?:^|(?<=[\n/,]))[ \t]*({NAME_WORD}\s+(?:{NAME_WORD}|[{_UP}]\.))\s+Dr\.(?=[\s,]|$)", re.MULTILINE),
        group=1,
    ),
    Rule("birth_name", "PERSON", _r(rf"\bgeb\.[ \t]+(?!\d|am\b|den\b)({NAME_SEQ})"), group=1),
    # "Einweisung durch G. Zorn", "Zuweisung durch Schreiber-Phí", "durchgeführt von Frau von und zu Barthel"
    Rule(
        "name_after_referral",
        "PERSON",
        _r(
            rf"(?:(?:Ein|Zu|Über)weisung|Notfallzuweisung|Betreuung|Mitbetreuung|Vorstellung|durchgeführt|Beurteilung[ \t]+\S+|"
            rf"[Rr]eferred|[Rr]eferral|[Ss]een|[Ee]xamined)(?:[ \t]+erfolgte?)?[ \t]+(?:durch|von|by)[ \t]+(?:(?:Frau|Herrn?|Dr\.|Prof\.)[ \t]+)*"
            rf"({_INITIALS}{NAME_SEQ})"
        ),
        group=1,
    ),
    # A signature: the name on the line right above the role ("Kettani" / "Oberärztin")
    Rule(
        "name_above_role",
        "PERSON",
        _r(
            rf"^[ \t]*((?:{_ACADEMIC}[ \t]+)*{_INITIALS}{NAME_SEQ_LINE})[ \t,]*\n[ \t]*(?:Leitende[rn]?[ \t]+|Komm\.[ \t]+)?"
            rf"(?:Ober|Stations|Assistenz|Fach|Chef|Konsiliar|Funktions|Haus)?(?:arzt|ärztin)\b{_ROLE_LINE_END}",
            re.MULTILINE,
        ),
        group=1,
    ),
    Rule(
        "name_above_role_en",
        "PERSON",
        _r(
            rf"^[ \t]*((?:{_ACADEMIC}[ \t]+)*{_INITIALS}{NAME_SEQ_LINE})[ \t,]*\n[ \t]*(?:Attending|Consultant|Resident|Senior|Chief)?[ \t]*"
            rf"(?:[Pp]hysician|[Ss]urgeon|MD|M\.D\.)\b{_ROLE_LINE_END}",
            re.MULTILINE,
        ),
        group=1,
    ),
    Rule("name_after_relative", "PERSON", _r(rf"\b(?:{_RELATIVES})[,:]?\s+({NAME_SEQ})"), group=1),
    # Whatever stands right before a birth date is a person: "Yıldırım, Emine, geb. 11.04.1966"
    Rule(
        "name_before_birth_date",
        "PERSON",
        _r(rf"({NAME_WORD},\s+{NAME_WORD}|{NAME_SEQ})(?=,?\s*\(?\s*(?:\*\s?\d|geb\.|geboren|born\b|DOB\b|D\.O\.B|d\.o\.b))"),
        group=1,
    ),
    # --- places and organisations with a clear shape -------------------------
    Rule(
        "postcode_and_city",
        "LOCATION",
        _r(rf"(?:^|(?<=[\s,(]))({_POSTCODE}[ \t]+{_CITY})(?=[ \t]*(?:[,.;)/\n]|$))", re.MULTILINE),
        group=1,
    ),
    Rule(
        "place_before_letter_date",
        "LOCATION",
        _r(rf"^[ \t]*({NAME_WORD}(?:[\s-]{NAME_WORD})?),[ \t]+(?:den[ \t]+|am[ \t]+)?(?=\d{{1,2}}\.[ \t]?\d{{1,2}}\.[ \t]?\d{{2,4}}|(?:{_MONTHS})\.?[ \t]+\d|\d{{1,2}}/\d{{1,2}}/\d{{2,4}})", re.MULTILINE | re.IGNORECASE),
        group=1,
    ),
    Rule("company", "ORG", _r(rf"((?:{NAME_WORD}\s+){{1,3}}(?:{_FIRM}))(?!\w)")),
    Rule("institution", "ORG", _r(rf"((?:{_INSTITUTION})[ \t]+(?:{NAME_WORD}(?:[ \t]+{NAME_WORD})?|{_CAPS_WORD}))(?![\w-])"), group=1),
    Rule("institution_hyphen", "ORG", _r(rf"((?:[{_UP}][{_LOW}]+-)+(?:Universität|Klinikum|Klinik|Krankenhaus)[ \t]+{NAME_WORD})(?![\w-])")),
    Rule(
        "institution_en",
        "ORG",
        _r(rf"((?:(?:St\.|Saint)[ \t]+)?(?:{NAME_WORD}(?:'s)?[ \t]+){{1,3}}(?:Hospital|Medical[ \t]+Center|Clinic|Health[ \t]+System|Infirmary)"
           rf"(?:,[ \t]+{NAME_WORD}(?:[ \t]+{NAME_WORD})?)?)(?![\w-])"),
    ),
    Rule("name_after_colleague", "PERSON", _r(rf"\b(?:{_COLLEAGUES})[ \t]+({NAME_SEQ})"), group=1),
    Rule("name_in_greeting", "PERSON", _r(rf"\b(?:Liebe[rs]?|Hallo|Dear|Hello|Hi)\s+({NAME_SEQ})"), group=1),
    Rule("name_before_email", "PERSON", _r(rf"({NAME_SEQ})\s*<[\w.+-]+@"), group=1),
    Rule(
        "name_labelled",
        "PERSON",
        _r(
            r"(?:[Nn]ame|Patientenname|Patient name|Vorname|Nachname|Surname|First name|Last name|"
            r"Patient|Patientin|Proband|Probandin|Angehörige[rn]?|Untersucher(?:in)?|Unterschrift|Unterzeichner(?:in)?|"
            r"Einweisende[rn]?\s+(?:Arzt|Ärztin)|Zuweiser(?:in)?|Behandelnde[rn]?\s+(?:Arzt|Ärztin)|Hausärztin|Hausarzt|"
            r"Signed|Signature|Examiner|Referring\s+(?:physician|doctor)|Attending(?:\s+physician)?|Dictated\s+by|"
            r"[Ff]irst\s+name|[Ll]ast\s+name|[Ff]amily\s+name|[Gg]iven\s+name|[Mm]aiden\s+name)[\"']?"
            r"(?:\*\*)?[ \t]*(?::|[ \t]is)[ \t]*(?:\*\*)?[ \t]*[\"']?"
            rf"({NAME_WORD}(?:,?\s+{NAME_WORD}){{0,2}})"
        ),
        group=1,
    ),
]


class PatternDetector:
    name = "pattern"

    def __init__(self, rules: list[Rule] | None = None):
        self.rules = rules if rules is not None else RULES

    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for rule in self.rules:
            for m in rule.regex.finditer(text):
                start, end = m.span(rule.group)
                value = text[start:end].strip()
                if not value:
                    continue
                if rule.name == "date_numeric" and not _day_and_month(int(m.group(1)), int(m.group(2))):
                    continue  # a dose like 10-0-10 is not a date
                if rule.entity_type == "PERSON":
                    value = _cut_at_line_end(text, start, value)
                    value, start = _trim_non_names(value, start)
                    if value and rule.name not in _TITLE_RULES:
                        value, start = _drop_leading_common_words(value, start)
                    if not value:
                        continue
                spans.append(Span(start, start + len(value), rule.entity_type, value, "pattern"))
        return _names_stop_at_addresses(text, spans)


# A title vouches for a name ("Herr Fall", "Dr. Lange"); elsewhere a common word cannot start one.
_TITLE_RULES = {"name_after_title", "name_after_academic_title", "name_before_title"}


def _drop_leading_common_words(value: str, start: int) -> tuple[str, int]:
    """"Aufnahme von Enikő Sousa": the name begins after the ordinary words, and ends before them."""
    from .stopwords import is_not_name_part as is_stopword

    words = list(re.finditer(r"\S+", value))
    begin = 0
    while begin < len(words) and (is_stopword(words[begin].group().strip(",.")) or words[begin].group() in ("von", "der", "die", "das")):
        begin += 1
    end = len(words)
    while end > begin and is_stopword(words[end - 1].group().strip(",.")):
        end -= 1
    if begin == end:
        return "", start
    return value[words[begin].start():words[end - 1].end()].rstrip(","), start + words[begin].start()


def _names_stop_at_addresses(text: str, spans: list[Span]) -> list[Span]:
    """"Dr. Steffen Schlauberger Kärntner Straße 33": the name ends where the street begins."""
    addresses = [s for s in spans if s.entity_type == "ADDRESS"]
    out = []
    for span in spans:
        if span.entity_type == "PERSON":
            for a in addresses:
                if span.start < a.start < span.end <= a.end:
                    value = text[span.start:a.start].rstrip(" \t,")
                    span = Span(span.start, span.start + len(value), "PERSON", value, span.source, span.score)
            if span.end <= span.start:
                continue
        out.append(span)
    return out


def _day_and_month(first: int, second: int) -> bool:
    """12.05.1975 and, in English, 03/14/1955: one number is a month, the other can be a day."""
    return 1 <= first <= 31 and 1 <= second <= 31 and (first <= 12 or second <= 12)


def _cut_at_line_end(text: str, start: int, value: str) -> str:
    """"Herr Max Müller" + new line + "Geburtsdatum: ..." : the next line is not part of the name.

    Only a long line that was wrapped automatically can continue a name on the next line.
    """
    match = re.search(r"\s*\n\s*", value)
    if match is None:
        return value
    line_start = text.rfind("\n", 0, start) + 1
    wrapped = start + match.start() - line_start >= _WRAPPED_LINE
    after = value[match.end() :]
    next_word_end = start + match.end() + len(after.split()[0]) if after.split() else start + len(value)
    if wrapped and text[next_word_end : next_word_end + 1] != ":":
        return value
    return value[: match.start()]


def _trim_non_names(value: str, start: int) -> tuple[str, int]:
    """A name stops at the first word that cannot be part of it; leading such words are dropped."""
    words = list(re.finditer(r"\S+", value))
    begin = 0
    while begin < len(words) and words[begin].group().strip(",.") in _NOT_NAMES:
        begin += 1
    end = begin
    while end < len(words) and words[end].group().strip(",.") not in _NOT_NAMES:
        end += 1
    if begin == end:
        return "", start
    first, last = words[begin], words[end - 1]
    trimmed = value[first.start() : last.end()].rstrip(",")
    if trimmed.islower():
        return "", start  # only particles like "van" are left
    return trimmed, start + first.start()
