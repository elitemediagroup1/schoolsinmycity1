"""Join published NCES school characteristics to same-year EDGE locations."""

import csv
from html.parser import HTMLParser
from io import BytesIO, TextIOWrapper
import logging
import re
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

CCD = "https://nces.ed.gov/ccd/Data/zip/ccd_sch_029_2425_w_1a_073025.zip"
PSS_INDEX = "https://nces.ed.gov/surveys/pss/pssdata.asp"
# 2023–24 PSS public-use manual, derived variables LOGR2024 and HIGR2024.
PSS_GRADES = ["", "ungraded", "pre-K", "kindergarten", "transitional kindergarten",
              "transitional first grade", *map(str, range(1, 13))]


class SurveyLinks(HTMLParser):
    """Read ZIP links from the NCES data table, scoped to one survey year."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = {"text": [], "links": []}
            self.row.append(self.cell)
        elif tag == "a" and self.cell is not None:
            href = dict(attrs).get("href")
            if href:
                self.cell["links"].append(href)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"].append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = self.cell = None


def private_download(index_html):
    parser = SurveyLinks()
    parser.feed(index_html)
    for cells in parser.rows:
        if not cells or not re.search(r"2023\s*[-–]\s*(?:20)?24", "".join(cells[0]["text"])):
            continue
        for cell in cells:
            text = " ".join(cell["text"]).casefold()
            if "text" not in text and "csv" not in text:
                continue
            for href in cell["links"]:
                url = urljoin(PSS_INDEX, href)
                if urlsplit(url).hostname == "nces.ed.gov" and urlsplit(url).path.lower().endswith(".zip"):
                    return url
    raise ValueError("No public-use text ZIP linked in the 2023–24 PSS row")


def read_bytes(url):
    request = Request(url, headers={"User-Agent": "SchoolsInMyCity-NCES-Directory/1"})
    with urlopen(request, timeout=90) as response:
        return response.read()


def table(zip_bytes, required):
    with ZipFile(BytesIO(zip_bytes)) as archive:
        for member in archive.namelist():
            if not member.lower().endswith(".csv"):
                continue
            with archive.open(member) as file:
                # CCD files sometimes include a BOM. Decode Windows punctuation
                # in older PSS exports when a file isn't UTF-8.
                raw = file.read()
            try:
                raw.decode("utf-8-sig")
                encoding = "utf-8-sig"
            except UnicodeDecodeError:
                encoding = "cp1252"
            records = csv.DictReader(TextIOWrapper(BytesIO(raw), encoding=encoding, newline=""))
            fields = [field.upper().strip() for field in records.fieldnames or []]
            if required <= set(fields):
                records.fieldnames = fields
                yield from records
                return
    raise ValueError("No CSV with expected fields in NCES characteristics archive")


def public_grade(value):
    if value.isdigit() and 1 <= int(value) <= 12:
        return str(int(value))
    return {"PK": "pre-K", "KG": "kindergarten", "TK": "transitional kindergarten",
            "UG": "ungraded", "AE": "adult education"}.get(value, "")


def private_grade(value):
    if value.isdigit() and 0 < int(value) < len(PSS_GRADES):
        return PSS_GRADES[int(value)]
    return ""


def public_details(record):
    district = record.get("LEA_NAME", "").strip()
    return {
        "district": district if district.casefold() not in {"n", "m", "†", "missing", "not applicable"} else "",
        "grade_low": public_grade(record["GSLO"].strip()),
        "grade_high": public_grade(record["GSHI"].strip()),
        "charter": record.get("CHARTER_TEXT", "").strip().casefold() == "yes",
    }


def private_details(record):
    count = record.get("NUMSTUDS", "").strip()
    return {
        "grade_low": private_grade(record["LOGR2024"].strip()),
        "grade_high": private_grade(record["HIGR2024"].strip()),
        "enrollment": int(count) if count.isdigit() else None,
    }


def enrich(schools):
    """Leave location rows intact if a supplementary source isn't available."""
    for sector, year, identifier, required, decode in [
        ("Public", "202425", "NCESSCH", {"GSLO", "GSHI", "LEA_NAME"}, public_details),
        ("Private", "202324", "PPIN", {"LOGR2024", "HIGR2024", "NUMSTUDS"}, private_details),
    ]:
        candidates = {}
        for school in schools:
            digits = re.sub(r"\D", "", school["year"])
            if len(digits) == 8:
                digits = digits[:4] + digits[-2:]
            if sector == school["sector"] and digits == year:
                candidates[school["id"]] = school
        if not candidates:
            continue
        try:
            url = CCD if sector == "Public" else private_download(read_bytes(PSS_INDEX).decode("utf-8", errors="replace"))
            facts = {}
            for record in table(read_bytes(url), required | {identifier}):
                key = record[identifier].strip()
                if key in candidates:
                    facts[key] = decode(record)
            for key, details in facts.items():
                candidates[key].update(details)
            logging.info("%s characteristics matched %d of %d locations", sector, len(facts), len(candidates))
        except (URLError, TimeoutError, ValueError, BadZipFile) as error:
            logging.warning("Using %s EDGE locations without survey characteristics: %s", sector, error)
