"""Fetch the two NCES EDGE school directories and render location records.

Run python3 scripts/k12_directory.py --output build-data/k12.json before
building the site. City refers to the reported address locality. The NCES
location surveys do not define attendance zones or offer admission guidance.
"""

import argparse
import csv
from collections import Counter, defaultdict
from html import escape
from io import StringIO
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from k12_characteristics import enrich, read_bytes
from school_status import status_section

STATES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV "
    "WI WY".split()
)
SERVICE = "https://services1.arcgis.com/Ua5sjt3LWTPigjyD/arcgis/rest/services"
LAYERS = {
    "Public": ("Public_School_Locations_Current", "NCESSCH", "ccd/schoolsearch/school_detail.asp"),
    "Private": ("Private_School_Locations_Current", "PPIN", "surveys/pss/privateschoolsearch/school_detail.asp"),
}
COLUMNS = ["NAME", "STATE", "CITY", "STREET", "ZIP", "NMCNTY", "SCHOOLYEAR"]


def read_query(layer, **params):
    url = f"{SERVICE}/{layer}/FeatureServer/0/query"
    query = urlencode({"f": "json", **params}).encode("ascii")
    for attempt in range(5):
        try:
            request = Request(url, data=query, headers={"User-Agent": "SchoolsInMyCity-NCES-Directory/1"})
            with urlopen(request, timeout=90) as response:
                result = json.load(response)
            if "error" in result:
                raise ValueError(f"NCES query failed for {layer}: {result['error']}")
            return result
        except HTTPError as exc:
            if exc.code != 429 and not 500 <= exc.code < 600:
                raise ValueError(f"NCES {layer} query {params.get('where', '')} returned HTTP {exc.code}") from exc
            if attempt == 4:
                raise
        except (URLError, TimeoutError):
            if attempt == 4:
                raise
        time.sleep(2 ** attempt)


def clean(attributes, field):
    return str(attributes.get(field) or "").strip()


def paged_attributes(sector):
    layer, id_field, _ = LAYERS[sector]
    states_sql = ",".join(f"'{state}'" for state in sorted(STATES))
    where = f"STATE IN ({states_sql})"
    ids = read_query(layer, where=where, returnIdsOnly="true")["objectIds"]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError(f"Unexpected NCES object ID inventory for {sector}")
    ids.sort()
    for start in range(0, len(ids), 250):
        batch = ids[start:start + 250]
        response = read_query(
            layer,
            where=f"OBJECTID BETWEEN {batch[0]} AND {batch[-1]} AND {where}",
            outFields=",".join(["OBJECTID", id_field, *COLUMNS]),
            returnGeometry="false",
        )
        attributes = [item["attributes"] for item in response["features"]]
        returned = [a["OBJECTID"] for a in attributes]
        if len(returned) != len(batch) or set(returned) != set(batch):
            raise ValueError(f"Incomplete NCES batch for {sector} at offset {start}")
        yield from attributes


# Year-specific downloads provided by NCES through the federal data catalog.
EXPORTS = {
    "Public": "10e02c7ba56b4ef4a6a050f212f75134",
    "Private": "327cbe40d24f43bd9887305ec2946c2a",
}


def published_attributes(sector):
    item = EXPORTS[sector]
    url = f"https://data-nces.opendata.arcgis.com/api/download/v1/items/{item}/csv?layers=0"
    data = read_bytes(url).decode("utf-8-sig")
    reader = csv.DictReader(StringIO(data))
    fields = [name.upper().strip() for name in reader.fieldnames or []]
    if not {LAYERS[sector][1], *COLUMNS} <= set(fields):
        raise ValueError(f"Unexpected fields from the published {sector} CSV")
    reader.fieldnames = fields
    return [row for row in reader if clean(row, "STATE") in STATES]


def fetch_schools(sector):
    _, id_field, profile = LAYERS[sector]
    try:
        attributes = published_attributes(sector)
    except (URLError, TimeoutError, ValueError) as error:
        logging.warning("Published %s CSV unavailable (%s); querying individual record batches", sector, error)
        attributes = paged_attributes(sector)
    rows = []
    for values in attributes:
        identifier = clean(values, id_field)
        if identifier.isdigit():
            identifier = identifier.zfill(12 if sector == "Public" else 8)
        zip_code = clean(values, "ZIP")
        row = {
            "id": identifier,
            "name": clean(values, "NAME"),
            "sector": sector,
            "state": clean(values, "STATE"),
            "city": clean(values, "CITY"),
            "street": clean(values, "STREET"),
            "zip": zip_code.zfill(5) if zip_code.isdigit() else zip_code,
            "county": clean(values, "NMCNTY"),
            "year": clean(values, "SCHOOLYEAR"),
            "url": f"https://nces.ed.gov/{profile}?" + urlencode({"ID": identifier}),
        }
        if not re.fullmatch(r"[a-zA-Z0-9]+", identifier) or not row["name"] or not row["year"]:
            raise ValueError(f"Incomplete NCES {sector} record, object {identifier}")
        rows.append(row)
    if {row["state"] for row in rows} != STATES:
        raise ValueError(f"Missing or unexpected states in {sector} directory")
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError(f"Duplicate school identifiers in {sector} directory")
    return rows


def restore_name_casing(schools):
    """Use casing observed elsewhere in NCES; leave ambiguous words and acronyms alone."""
    words = re.compile(r"[^\W\d_]+(?:[’'][^\W\d_]+)*", re.UNICODE)
    observed = defaultdict(Counter)
    for school in schools:
        if not school["name"].isupper():
            for word in words.findall(school["name"]):
                observed[word.casefold()][word] += 1
    # Restore only unambiguous spellings used at least twice in mixed-case names.
    spellings = {}
    for key, counts in observed.items():
        if len(counts) == 1:
            spelling, frequency = counts.most_common(1)[0]
            if frequency >= 2:
                spellings[key] = spelling
    common = ("school schools elementary middle high academy public charter primary secondary "
              "district center centre county community regional preparatory leadership "
              "magnet learning education educational technical technology career early childhood "
              "kindergarten arts sciences science virtual online university north south east west")
    spellings.update({word: word.capitalize() for word in common.split()})
    spellings.update({word: word for word in ("and", "for", "the", "of", "at", "in")})
    for school in schools:
        name = school["name"]
        if name.isupper():
            def replace(match):
                token = match.group()
                if len(token) < 3 and token.casefold() not in {"of", "at", "in"}:
                    return token
                return spellings.get(token.casefold(), token)
            formatted = words.sub(replace, name)
            school["name"] = formatted[:1].upper() + formatted[1:]


def school_facts(row):
    kind = "Public charter" if row.get("charter") else row["sector"]
    details = [f"{kind} school"]
    if row.get("district"):
        details.append(row["district"])
    low, high = row.get("grade_low"), row.get("grade_high")
    if low and high:
        if low == high:
            details.append(f"Grade {low}" if low.isdigit() else low[:1].upper() + low[1:])
        else:
            details.append(f"Grades {low}–{high}")
    if row.get("enrollment") is not None:
        details.append(f'{row["enrollment"]:,} students in K–12 and ungraded classes')
    if row.get("status"):
        details.append(f'Reported status: {row["status"]}')
    return " · ".join(details)


def attach_school_notes(schools, path):
    """Match sourced editorial to the same federal IDs used for the page anchors."""
    if not path.is_file():
        return
    notes = json.loads(path.read_text(encoding="utf-8"))
    for school in schools:
        key = f'{school["sector"].lower()}-{school["id"]}'
        if key not in notes:
            continue
        note = notes.pop(key)
        for field in ("heading", "text", "source_url", "source_label"):
            if not isinstance(note.get(field), str) or not note[field].strip():
                raise ValueError(f"Missing {field} for {key}")
        source = urlsplit(note["source_url"])
        if source.scheme != "https" or not source.hostname or source.username or source.password:
            raise ValueError(f"Invalid editorial source for {key}")
        school["editorial"] = note
    if notes:
        raise ValueError(f"Unknown school editorial IDs: {sorted(notes)}")


def grade_shortlist(rows):
    """Index reported entry grades without implying feeder patterns or admission."""
    from school_context import grade_span, grade, normalized, EXCLUDED_STATUS
    groups = defaultdict(list)
    for row in rows:
        bounds = grade_span(row)
        if bounds and not row.get("status_review") and normalized(row.get("status")) not in EXCLUDED_STATUS:
            groups[bounds[0]].append(row)
    if sum(map(len, groups.values())) < 2:
        return ""
    panels = []
    for start, campuses in sorted(groups.items()):
        links = []
        for campus in sorted(campuses, key=lambda c: c["name"].casefold()):
            anchor = escape(f'school-{campus["sector"].lower()}-{campus["id"]}')
            end = grade_span(campus)[1]
            span = "only" if end == start else f"through {grade(end)}"
            links.append(f'<li><a href="#{anchor}">{escape(campus["name"])}</a> · {grade(start)} {span}</li>')
        panels.append(f'<details><summary>Starts with {grade(start)} ({len(links)})</summary><ul>{"".join(links)}</ul></details>')
    return ('<div class="school-entry-grades"><h3>Where does each campus start?</h3>'
            '<p>Choose the first grade a campus reports to NCES to compare how long students can stay. '
            'Schools that start earlier may also accept students in later grades. Confirm openings and eligibility with the school.</p>'
            + "".join(panels) + "</div>")


def render_schools(rows, context=None):
    """Render supplied NCES records in a crawlable list; caller groups by location."""
    if not rows:
        return ""
    cards = []
    for row in sorted(rows, key=lambda r: (r["name"].casefold(), r["sector"], r["id"])):
        profile = escape(row["url"], quote=True)
        address = ", ".join(filter(None, [
            row["street"], row["city"], " ".join(filter(None, [row["state"], row["zip"]])),
        ]))
        description = school_facts(row)
        review = row.get("status_review")
        update = status_section(review, "h4") if review else ""
        if review:
            description = f'NCES directory record for {row["year"]} · {description}'
        contacts = []
        if not review and row.get("phone"):
            contacts.append(escape(row["phone"]))
        if not review and row.get("website"):
            contacts.append(f'<a href="{escape(row["website"], quote=True)}" aria-label="Website listed by NCES for {escape(row["name"])}">Website listed by NCES</a>')
        contact_line = "<p>" + " · ".join(contacts) + "</p>" if contacts else ""
        editorial = ""
        if note := row.get("editorial"):
            editorial = (
                f'<h4>{escape(note["heading"])}</h4><p>{escape(note["text"])}</p>'
                f'<p><a href="{escape(note["source_url"], quote=True)}">'
                f'{escape(note["source_label"])}</a></p>'
            )
        cards.append(
            f'<li itemscope itemtype="https://schema.org/School" id="school-{escape(row["sector"].lower(), quote=True)}-{escape(row["id"], quote=True)}">'
            f'<h3><a itemprop="sameAs" href="{profile}"><span itemprop="name">{escape(row["name"])}</span></a></h3>'
            f'{update}'
            f'<p>{escape(description)}</p><p itemprop="address">{escape(address)}</p>'
            f'{contact_line}<small>NCES, {escape(row["year"])}</small>'
            f'{(context or {}).get((row["sector"], row["id"]), "")}{editorial}</li>'
        )
    return (
        '<section aria-label="School directory"><h2>Schools listed at local addresses</h2>'
        '<p>These addresses come from the National Center for Education Statistics. '
        'Check public school assignment with the district for your home address.</p>'
        + grade_shortlist(rows) + '<ul class="school-results">' + "".join(cards) + '</ul></section>'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    schools = []
    for sector in LAYERS:
        schools.extend(fetch_schools(sector))
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    enrich(schools)
    restore_name_casing(schools)
    schools.sort(key=lambda r: (r["state"], r["city"], r["name"], r["sector"], r["id"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(schools, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
        os.replace(temporary, output)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    print(f"Saved {len(schools):,} NCES school records from {len(STATES)} states.")


if __name__ == "__main__":
    main()
