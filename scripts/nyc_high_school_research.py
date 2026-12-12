#!/usr/bin/env python3
"""Select uncovered NYC high schools with an exact DBN → BEDS → NCES join."""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

from lxml import html
from openpyxl import load_workbook


CCD_YEAR = "2024-2025"
DIRECTORY_INDEX = "https://infohub.nyced.org/reports/admissions-and-enrollment/directory-data"
DIRECTORY_SOURCE = (
    "https://infohub.nyced.org/docs/default-source/default-document-library/"
    "ose/fall-2024---hs-directory-data.xlsx"
)
DIRECTORY_2026_SOURCE = (
    "https://infohub.nyced.org/docs/default-source/default-document-library/"
    "ose/fall-2026---hs-directory-data-wgo.xlsx"
)
ADMISSIONS_2026_TIMELINE = (
    "https://www.schools.nyc.gov/enrollment/enroll-grade-by-grade/high-school/fall-2026-shsat-guide"
)
ADMISSIONS_CURRENT = "https://www.schools.nyc.gov/enrollment/enroll-grade-by-grade/high-school"
MYSCHOOLS = "https://www.myschools.nyc/en/schools/high-school/"
LCGMS_SOURCE = "https://www.nycenet.edu/PublicApps/LCGMS.aspx"
ARCHIVE_SOURCE = "https://data.cityofnewyork.us/d/wg9x-4ke6"
CCD_SOURCE = "https://nces.ed.gov/use-work/dataset/2024-25-common-core-data-ccd-universe-files-version-1a"
DBN = re.compile(r"[0-9]{2}[KMQRSX][0-9]{3}")
BEDS = re.compile(r"[0-9]{12}")
NY_SCHOOL_ID = re.compile(r"NY-[0-9]{12}-([0-9]{12})")
ACADEMIC_FIELDS = re.compile(
    r"(?:academicopportunities[1-9]|advancedplacement_courses|ell_programs|language_classes|"
    r"school_accessibility_description|program[0-9]+|method[0-9]+|requirement_[0-9]+_[0-9]+)"
)


def location_rows(path, archive=False):
    if archive:
        with path.open(encoding="utf-8-sig", newline="") as source:
            rows = csv.DictReader(source)
            if not {"system_code", "beds", "fiscal_year"}.issubset(rows.fieldnames or ()):
                raise ValueError("NYC Open Data location export lacks required fields")
            for row in rows:
                if row["fiscal_year"] != "2020":
                    raise ValueError("Expected the 2019–20 NYC Open Data location export")
                yield row["system_code"], row["beds"]
    else:
        # This official download is an HTML table encoded as UTF-16 despite its .xls suffix.
        table = html.fromstring(path.read_text(encoding="utf-16"))
        rows = ([cell.text_content().strip() for cell in row.xpath("./td|./th")]
                for row in table.xpath("//tr"))
        columns = next(rows)
        dbn = columns.index("ATS System Code")
        beds = columns.index("BEDS Number")
        for row in rows:
            yield row[dbn], row[beds]


def exact_pairs(rows):
    by_dbn = defaultdict(set)
    by_beds = defaultdict(set)
    for dbn, beds in rows:
        if DBN.fullmatch(dbn) and BEDS.fullmatch(beds):
            by_dbn[dbn].add(beds)
            by_beds[beds].add(dbn)
    return {
        dbn: beds
        for dbn, values in by_dbn.items()
        for beds in values
        if len(values) == len(by_beds[beds]) == 1
    }


def ccd_rows(path):
    with ZipFile(path) as archive:
        csv_files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(csv_files) != 1:
            raise ValueError("Expected one official CCD directory CSV in the ZIP")
        with archive.open(csv_files[0]) as source:
            rows = csv.DictReader(io.TextIOWrapper(source, encoding="utf-8-sig"))
            for row in rows:
                if row["SCHOOL_YEAR"] != CCD_YEAR:
                    raise ValueError(f"Expected CCD year {CCD_YEAR}")
                if row["ST"] == "NY":
                    yield row


def ccd_index(rows):
    by_beds = defaultdict(list)
    ids = Counter()
    for row in rows:
        match = NY_SCHOOL_ID.fullmatch(row["ST_SCHID"])
        if match and re.fullmatch(r"[0-9]{12}", row["NCESSCH"]):
            by_beds[match.group(1)].append(row)
            ids[row["NCESSCH"]] += 1
    return {
        beds: rows[0]
        for beds, rows in by_beds.items()
        if len(rows) == 1
        and ids[rows[0]["NCESSCH"]] == 1
        and rows[0]["UPDATED_STATUS_TEXT"] in {"Open", "New", "Changed Boundary/Agency", "Added"}
    }


def directory_rows(path, cycle=2024):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        notes = list(workbook["Notes"].values)
        if not any(f"Fall {cycle} High School Admissions" in str(row[0]) for row in notes if row):
            raise ValueError(f"Expected the Fall {cycle} high school directory")
        rows = workbook["Data"].values
        columns = next(rows)
        if not {"dbn", "school_name", "url"}.issubset(columns):
            raise ValueError("Missing required high school directory columns")
        for row in rows:
            yield dict(zip(columns, row))
    finally:
        workbook.close()


def pending_rows(path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            record = json.loads(line)
            if (
                record.get("state") == "NY" and record.get("sector") == "Public"
                and record.get("source_vintage") == CCD_YEAR
                and record.get("editorial_status") == "awaiting_individualized_editorial"
                and record.get("id") == f"public-{record.get('nces_id')}"
            ):
                yield record


def research_fields(school):
    return {
        key: value
        for key, value in school.items()
        if isinstance(key, str) and ACADEMIC_FIELDS.fullmatch(key) and value not in (None, "")
    }


def directory_index(directory):
    rows = list(directory)
    counts = Counter(row["dbn"] for row in rows)
    return {
        row["dbn"]: row for row in rows
        if isinstance(row["dbn"], str) and DBN.fullmatch(row["dbn"]) and counts[row["dbn"]] == 1
    }


def current_verification_url(dbn, historic_url, later_url):
    stable_url = MYSCHOOLS + dbn
    if later_url in (stable_url, stable_url + "/"):
        return stable_url + "/"
    numeric_link = re.escape(MYSCHOOLS) + r"[0-9]+/?"
    if isinstance(historic_url, str) and re.fullmatch(numeric_link, historic_url):
        return historic_url
    return MYSCHOOLS


def select(directory, live, historic, ccd, pending, later_directory=()):
    schools = list(directory)
    directory_counts = Counter(row["dbn"] for row in schools)
    later_schools = directory_index(later_directory)
    eligible = {row["nces_id"]: row for row in pending}
    stats = Counter()
    for school in schools:
        dbn = school["dbn"]
        if not isinstance(dbn, str) or not DBN.fullmatch(dbn) or directory_counts[dbn] != 1:
            stats["invalid_or_duplicate_directory_dbn"] += 1
            continue
        beds = live.get(dbn)
        if not beds:
            stats["no_unique_lcgms_mapping"] += 1
            continue
        if historic.get(dbn, beds) != beds:
            stats["archive_disagrees"] += 1
            continue
        federal = ccd.get(beds)
        if not federal:
            stats["no_unique_active_ccd_record"] += 1
            continue
        queued = eligible.get(federal["NCESSCH"])
        if not queued:
            stats["not_in_pending_queue"] += 1
            continue
        supplied_id = queued.get("state_school_id")
        if supplied_id is not None and supplied_id != federal["ST_SCHID"]:
            stats["queue_state_id_disagrees"] += 1
            continue
        later = later_schools.get(dbn)
        stats["selected"] += 1
        item = {
            "id": queued["id"],
            "route": queued["route"],
            "school": queued["name"],
            "dbn": dbn,
            "beds": beds,
            "state_school_id": federal["ST_SCHID"],
            "ccd_school_year": CCD_YEAR,
            "ccd_source_url": CCD_SOURCE,
            "location_source_url": LCGMS_SOURCE,
            "archive_source_url": ARCHIVE_SOURCE if dbn in historic else None,
            "historic_directory_source_url": DIRECTORY_SOURCE,
            "directory_index_url": DIRECTORY_INDEX,
            "directory_vintage": "Fall 2024 high school admissions (historical)",
            "current_verification_url": current_verification_url(
                dbn, school.get("url"), later.get("url") if later else None
            ),
            "current_admissions_timeline_url": ADMISSIONS_CURRENT,
            "historic_research_fields": research_fields(school),
        }
        if later is not None:
            stats["with_fall_2026_directory"] += 1
            item["fall_2026_admissions_directory"] = {
                "dbn": dbn,
                "cycle": "Fall 2026 high school admissions (prior cycle)",
                "entry_school_year": "2026-2027",
                "source_url": DIRECTORY_2026_SOURCE,
                "timeline_source_url": ADMISSIONS_2026_TIMELINE,
                "research_fields": research_fields(later),
            }
        yield item
    print(json.dumps(dict(stats), sort_keys=True), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True, help="Official Fall 2024 NYCPS workbook")
    parser.add_argument("--directory-2026", type=Path, help="Optional official Fall 2026 NYCPS workbook")
    parser.add_argument("--lcgms", type=Path, required=True, help="Official NYC DOE location spreadsheet")
    parser.add_argument("--archive", type=Path, required=True, help="NYC Open Data 2019–20 school locations CSV")
    parser.add_argument("--ccd", type=Path, required=True, help="Official 2024–25 federal school directory ZIP")
    parser.add_argument("--coverage", type=Path, required=True, help="Remaining K–12 coverage JSONL")
    args = parser.parse_args()
    try:
        for row in select(
            directory_rows(args.directory),
            exact_pairs(location_rows(args.lcgms)),
            exact_pairs(location_rows(args.archive, archive=True)),
            ccd_index(ccd_rows(args.ccd)),
            pending_rows(args.coverage),
            directory_rows(args.directory_2026, 2026) if args.directory_2026 else (),
        ):
            print(json.dumps(row, ensure_ascii=False))
    except (KeyError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
