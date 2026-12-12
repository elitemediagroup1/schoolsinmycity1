"""Join published NCES school characteristics to same-year EDGE locations."""

import csv
from io import BytesIO, TextIOWrapper
import logging
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

CCD = "https://nces.ed.gov/ccd/Data/zip/ccd_sch_029_2425_w_1a_073025.zip"
PSS = "https://nces.ed.gov/surveys/pss/zip/pss2324_pu_csv.zip"
# 2023–24 PSS public-use manual, derived variables LOGR2024 and HIGR2024.
PSS_GRADES = ["", "ungraded", "pre-K", "kindergarten", "transitional kindergarten",
              "transitional first grade", *map(str, range(1, 13))]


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
    if value.isdigit() and 1 <= int(value) <= 13:
        return str(int(value))
    return {"PK": "pre-K", "KG": "kindergarten", "TK": "transitional kindergarten",
            "UG": "ungraded", "AE": "adult education"}.get(value, "")


def private_grade(value):
    if value.removesuffix(".0").isdigit() and 0 < int(float(value)) < len(PSS_GRADES):
        return PSS_GRADES[int(float(value))]
    return ""


def public_details(record):
    district = record.get("LEA_NAME", "").strip()
    details = {
        "district": district if district.casefold() not in {"n", "m", "†", "missing", "not applicable"} else "",
        "grade_low": public_grade(record["GSLO"].strip()),
        "grade_high": public_grade(record["GSHI"].strip()),
        "charter": record.get("CHARTER_TEXT", "").strip().casefold() == "yes",
    }
    # These are state-assigned identifiers as reported by CCD. Preserve
    # punctuation, internal spaces and leading zeroes for exact source joins.
    for column, field in (("ST_SCHID", "state_school_id"), ("ST_LEAID", "state_district_id")):
        value = (record.get(column) or "").strip()
        if value.casefold() not in {"", "m", "n", "n/a", "s", "†", "‡", "–", "-1", "-2", "-3",
                                    "missing", "not applicable", "not reported", "suppressed"}:
            details[field] = value
    website = record.get("WEBSITE", "").strip()
    if website.lower().startswith("www."):
        website = "https://" + website
    try:
        parsed = urlsplit(website)
        if parsed.scheme in {"http", "https"} and parsed.hostname and "." in parsed.hostname and not parsed.username:
            details["website"] = website
    except ValueError:
        pass
    phone = record.get("PHONE", "").strip()
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10 and len(set(digits)) > 2:
        details["phone"] = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    status = record.get("UPDATED_STATUS_TEXT", "").strip() or record.get("SY_STATUS_TEXT", "").strip()
    if status.casefold() in {"closed", "inactive", "future", "reopened", "new", "added"}:
        details["status"] = status
    preferred_name = record.get("SCH_NAME", "").strip()
    if preferred_name and not preferred_name.isupper():
        details["name"] = preferred_name
    return details


def private_details(record):
    count = record.get("NUMSTUDS", "").strip().removesuffix(".0")
    return {
        "grade_low": private_grade(record["LOGR2024"].strip()),
        "grade_high": private_grade(record["HIGR2024"].strip()),
        "enrollment": int(count) if count.isdigit() else None,
    }


def enrich(schools):
    """Leave location rows intact if a supplementary source isn't available."""
    for sector, year, identifier, required, decode in [
        ("Public", "202425", "NCESSCH",
         {"GSLO", "GSHI", "LEA_NAME", "ST_SCHID", "ST_LEAID"}, public_details),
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
            url = CCD if sector == "Public" else PSS
            facts = {}
            for record in table(read_bytes(url), required | {identifier}):
                key = record[identifier].strip()
                if key in candidates:
                    facts[key] = decode(record)
            for key, details in facts.items():
                candidates[key].update(details)
            logging.info("%s characteristics matched %d of %d locations", sector, len(facts), len(candidates))
        except (URLError, TimeoutError, ValueError, BadZipFile, NotImplementedError) as error:
            logging.warning("Using %s EDGE locations without survey characteristics: %s", sector, error)
