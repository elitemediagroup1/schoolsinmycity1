"""Build the site's city inventory from U.S. Census Bureau Gazetteer places."""

import argparse
import csv
import io
import json
import re
import unicodedata
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path


STATES = dict(entry.split(":", 1) for entry in """
AL:Alabama;AK:Alaska;AZ:Arizona;AR:Arkansas;CA:California;CO:Colorado;
CT:Connecticut;DE:Delaware;FL:Florida;GA:Georgia;HI:Hawaii;ID:Idaho;
IL:Illinois;IN:Indiana;IA:Iowa;KS:Kansas;KY:Kentucky;LA:Louisiana;
ME:Maine;MD:Maryland;MA:Massachusetts;MI:Michigan;MN:Minnesota;MS:Mississippi;
MO:Missouri;MT:Montana;NE:Nebraska;NV:Nevada;NH:New Hampshire;NJ:New Jersey;
NM:New Mexico;NY:New York;NC:North Carolina;ND:North Dakota;OH:Ohio;
OK:Oklahoma;OR:Oregon;PA:Pennsylvania;RI:Rhode Island;SC:South Carolina;
SD:South Dakota;TN:Tennessee;TX:Texas;UT:Utah;VT:Vermont;VA:Virginia;
WA:Washington;WV:West Virginia;WI:Wisconsin;WY:Wyoming
""".strip().replace("\n", "").split(";"))

SOURCE = ("https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
          "2026_Gazetteer/2026_Gaz_place_national.zip")
PROFILE = "https://data.census.gov/profile?g="
PLACE_SUFFIX = re.compile(
    r" (?:city and borough|consolidated government|unified government|"
    r"metropolitan government|metro government|urban county|"
    r"municipality|borough|city|town|village|CDP)$"
)


def slugify(value):
    ascii_name = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def _rows(source):
    if source is None:
        with urllib.request.urlopen(SOURCE, timeout=120) as response:
            raw = response.read()
    else:
        raw = Path(source).read_bytes()
    if zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            files = [name for name in archive.namelist() if name.lower().endswith(".txt")]
            if len(files) != 1:
                raise ValueError("Expected one text file in the national places archive")
            raw = archive.read(files[0])
    try:
        data = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        data = raw.decode("latin-1")
    header = data.splitlines()[0]
    reader = csv.DictReader(io.StringIO(data), delimiter="|" if "|" in header else "\t")
    reader.fieldnames = [name.strip() for name in reader.fieldnames]
    required = {"USPS", "GEOID", "NAME", "INTPTLAT", "INTPTLONG", "ALAND_SQMI", "LSAD"}
    if not required.issubset(reader.fieldnames):
        raise ValueError(f"Missing Gazetteer columns: {required.difference(reader.fieldnames)}")
    return reader


def load_cities(source=None):
    """Read all 50 states and retain the site's existing Staten Island borough route."""
    cities = []
    seen = set()
    for row in _rows(source):
        state = row["USPS"].strip()
        if state not in STATES:
            continue
        geoid = row["GEOID"].strip()
        if not re.fullmatch(r"\d{7}", geoid) or geoid in seen:
            raise ValueError(f"Invalid or repeated Census place GEOID: {geoid}")
        seen.add(geoid)
        census_name = row["NAME"].strip()
        # Some Census labels end in a county qualifier or '(balance)'. Preserve it.
        name = PLACE_SUFFIX.sub("", census_name)
        if geoid == "3651000":
            name = "New York City"
        aliases = [census_name, PLACE_SUFFIX.sub("", census_name)]
        cities.append({
            "state": state, "state_slug": slugify(STATES[state]), "name": name,
            "slug": slugify(name), "geoid": geoid, "census_name": census_name,
            "aliases": sorted(set(aliases) - {name}),
            "latitude": float(row["INTPTLAT"]), "longitude": float(row["INTPTLONG"]),
            "land_sqmi": float(row["ALAND_SQMI"]), "lsad": row["LSAD"].strip(),
            "source_url": PROFILE + "160XX00US" + geoid,
        })
    absent = set(STATES) - {row["state"] for row in cities}
    if absent:
        raise ValueError("National inventory is missing states: " + ", ".join(sorted(absent)))
    cities.append({
        "state": "NY", "state_slug": "new-york", "name": "Staten Island",
        "slug": "staten-island", "geoid": None, "census_name": "Staten Island borough",
        "aliases": ["Staten Island borough"], "latitude": None, "longitude": None,
        "land_sqmi": None, "lsad": None,
        "source_url": PROFILE + "060XX00US3608570915",
    })
    counts = Counter((city["state"], city["slug"]) for city in cities)
    for city in cities:
        if counts[(city["state"], city["slug"])] > 1:
            city["slug"] += "-" + city["geoid"]
    routes = {(city["state"], city["slug"]) for city in cities}
    if len(routes) != len(cities):
        raise ValueError("Gazetteer names produced ambiguous site routes")
    return sorted(cities, key=lambda city: (city["state_slug"], city["slug"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", help="Local national places ZIP or pipe/tab-delimited text")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cities = load_cities(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(cities, ensure_ascii=False, separators=(",", ":")) + "\n",
                           encoding="utf-8")
    print(f"Saved {len(cities):,} city and community records across 50 states.")
