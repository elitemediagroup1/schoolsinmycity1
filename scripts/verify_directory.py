"""Verify a rendered nationwide directory against the inventories used to build it."""

import argparse
from collections import Counter
from html.parser import HTMLParser
import json
import os
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
DOMAIN = "schoolsinmycity.com"


class SchoolCard:
    def __init__(self):
        self.headings = set()
        self.paragraphs = set()
        self.links = set()


class Page(HTMLParser):
    def __init__(self, authored_ids=()):
        super().__init__(convert_charrefs=True)
        self.canonicals = []
        self.noindex = False
        self.links = set()
        self.headings = set()
        self.heading = None
        self.school_ids = set()
        self.authored_ids = authored_ids
        self.school_cards = []
        self.card = None
        self.card_depth = 0
        self.paragraph = None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag in ("h2", "h4"):
            self.heading = []
        if tag == "li":
            anchor = fields.get("id") or ""
            if anchor.startswith("school-"):
                school_id = anchor[7:]
                self.school_ids.add(school_id)
                if self.card is not None:
                    raise ValueError(f"Nested school card: {anchor}")
                if school_id in self.authored_ids:
                    self.card = SchoolCard()
                    self.school_cards.append((school_id, self.card))
            if self.card is not None:
                self.card_depth += 1
        if tag == "p" and self.card is not None:
            self.paragraph = []
        if tag == "br" and self.paragraph is not None:
            self.paragraph.append(" ")
        if tag == "link" and "canonical" in (fields.get("rel") or "").lower().split():
            self.canonicals.append(fields.get("href"))
        if tag == "meta" and (fields.get("name") or "").lower() == "robots":
            self.noindex |= "noindex" in (fields.get("content") or "").lower()
        if tag == "a" and fields.get("href"):
            self.links.add(fields["href"])
            if self.card is not None:
                self.card.links.add(fields["href"])

    def handle_data(self, data):
        if self.heading is not None:
            self.heading.append(data)
        if self.paragraph is not None:
            self.paragraph.append(data)

    def handle_endtag(self, tag):
        if tag in ("h2", "h4") and self.heading is not None:
            heading = " ".join("".join(self.heading).split())
            self.headings.add(heading)
            if tag == "h4" and self.card is not None:
                self.card.headings.add(heading)
            self.heading = None
        if self.card is not None:
            if tag == "p" and self.paragraph is not None:
                self.card.paragraphs.add(" ".join("".join(self.paragraph).split()))
                self.paragraph = None
            if tag == "li":
                self.card_depth -= 1
                if self.card_depth == 0:
                    self.card = None
                    self.paragraph = None


def read_page(site, route, authored_ids=()):
    page = Page(authored_ids)
    page.feed((site / route).read_text(encoding="utf-8"))
    page.close()
    return page


def check_canonical(page, route):
    if len(page.canonicals) != 1 or local_path(page.canonicals[0] or "") != route:
        raise ValueError(f"Expected a self-referencing canonical: {route}")


def check_note(page, route, note):
    heading = " ".join(note["heading"].split())
    if heading not in page.headings or note["source_url"] not in page.links:
        raise ValueError(f"Local guidance heading or official source link missing: {route}")


def check_school_cards(page, route, school_notes, checked):
    for school_id, card in page.school_cards:
        location = f"{route}#school-{school_id}"
        if school_id in checked:
            raise ValueError(f"Duplicate authored school ID: {location} (first seen on {checked[school_id]})")
        note = school_notes[school_id]
        check_note(card, location, note)
        if " ".join(note["text"].split()) not in card.paragraphs:
            raise ValueError(f"School guidance answer missing or changed: {location}")
        checked[school_id] = route


def local_path(url):
    parsed = urlsplit(url)
    parts = unquote(parsed.path)
    if (parsed.scheme != "https" or parsed.netloc != DOMAIN or parsed.query
            or parsed.fragment or not parts.startswith("/") or "//" in parts
            or ".." in PurePosixPath(parts).parts):
        raise ValueError(f"Invalid site URL: {url}")
    return parts.lstrip("/") + ("index.html" if parts.endswith("/") else "")


def sitemap_pages(site):
    waiting = ["sitemap.xml"]
    seen_maps = set()
    pages = set()
    while waiting:
        path = waiting.pop()
        if path in seen_maps:
            raise ValueError(f"Duplicate or recursive sitemap: {path}")
        seen_maps.add(path)
        file = site / path
        if file.stat().st_size > 52_428_800:
            raise ValueError(f"Sitemap exceeds 50 MiB: {path}")
        root = ElementTree.parse(file).getroot()
        if root.tag not in (NS + "sitemapindex", NS + "urlset") or not 0 < len(root) <= 50_000:
            raise ValueError(f"Invalid sitemap root or entry count: {path}")
        for child in root:
            item = local_path(child.findtext(NS + "loc") or "")
            if root.tag == NS + "sitemapindex":
                waiting.append(item)
            elif item in pages or not (site / item).is_file():
                raise ValueError(f"Duplicate or missing sitemap destination: {item}")
            else:
                pages.add(item)
    return pages


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_college_boxes(site, colleges):
    totals = Counter(row["stateSlug"] for row in colleges)
    markup = (site / "college.html").read_text(encoding="utf-8")
    cards = re.findall(r'<a class="college-state-summary-card" href="colleges/([^/]+)/">\s*<strong>([0-9,]+)</strong>', markup)
    actual = {slug: int(count.replace(",", "")) for slug, count in cards}
    if len(cards) != 50 or actual != totals:
        raise ValueError("College state cards must match all 50 state inventory totals")
    # A short answer or a status notice must never inflate full-guide counts.
    profiles = read_json(site / "content/college-profiles-local.json")
    guides = Counter(row["stateSlug"] for row in colleges if row["unitid"] in profiles)
    if sum(guides.values()) != len(profiles):
        raise ValueError("Unmatched full college profile in the campus inventory")
    labels = re.findall(r'<a class="college-state-summary-card" href="colleges/([^/]+)/">\s*'
                        r'<strong>[0-9,]+</strong><span>([^<]+)</span>', markup)
    if len(labels) != 50 or {slug for slug, _ in labels} != set(totals):
        raise ValueError("Missing state listing or full-guide labels")
    for slug, label in labels:
        count = guides[slug]
        suffix = "guide" if count == 1 else "guides"
        expected = "college listings" + (f" · {count:,} full {suffix}" if count else "")
        if label != expected:
            raise ValueError(f"Check full college guide count for {slug}: {label}")
    for slug in totals:
        if not (site / "colleges" / slug / "index.html").is_file():
            raise ValueError(f"Missing college state card destination for {slug}")


def verify(site, cities, schools, colleges):
    verify_college_boxes(site, colleges)
    sitemap = sitemap_pages(site)
    states = {city["state_slug"] for city in cities}
    if len(states) != 50:
        raise ValueError(f"Expected 50 states in city inventory; found {len(states)}")
    state_notes = read_json(site / "content/state-local.json")
    capital_notes = read_json(site / "content/capital-local.json")
    city_notes = capital_notes.copy()
    for region in ("west", "midwest", "south", "northeast"):
        batch = site / "content" / f"{region}-local.json"
        if batch.exists():
            city_notes.update(read_json(batch))
    school_file = site / "content/school-local.json"
    topics_file = site / "content/city-college-topics.json"
    college_topics = set(read_json(topics_file)) if topics_file.exists() else set()
    school_notes = read_json(school_file) if school_file.exists() else {}
    checked_school_notes = {}
    if set(state_notes) != states:
        raise ValueError("State notes must cover all 50 states")
    capital_states = [key.split("/")[0] for key in capital_notes]
    if len(capital_states) != len(states) or set(capital_states) != states:
        raise ValueError("Capital notes must cover one city in each of the 50 states")
    city_keys = {f"{city['state_slug']}/{city['slug']}" for city in cities}
    if not set(capital_notes) <= city_keys:
        raise ValueError("Capital note keys are missing from the city inventory")
    expected = set()
    for state in states:
        route = f"states/{state}/index.html"
        check_note(read_page(site, route), route, state_notes[state])
        for section in ("", "k12/", "college/", "services/"):
            expected.add(f"states/{state}/{section}index.html")
    service_categories = (
        "tutoring", "iep-504-support", "therapy-wellness", "after-school-enrichment",
        "college-career-planning", "transportation-wraparound-help",
    )
    for city in cities:
        prefix = f"states/{city['state_slug']}/cities/{city['slug']}/"
        for section in ("k12", "colleges", "services"):
            expected.add(f"{prefix}{section}/index.html")
        for category in service_categories:
            expected.add(f"{prefix}services/{category}/index.html")
    for college in colleges:
        path = college["path"]
        if path.startswith("/") or ".." in PurePosixPath(path).parts:
            raise ValueError(f"Invalid college path: {path}")
        expected.add(path)
        page = read_page(site, path)
        check_canonical(page, path)
        if page.noindex == (path in sitemap) or page.noindex == college.get("indexable", True):
            raise ValueError(f"College profile sitemap and robots metadata disagree: {path}")
    missing = [path for path in sorted(expected) if not (site / path).is_file()]
    if missing:
        raise ValueError(f"{len(missing)} inventory routes missing; first: {missing[:8]}")

    school_links = {row["url"] for row in schools}
    discovered = set()
    sector_counts = Counter(row["sector"] for row in schools)
    if len(school_links) != len(schools):
        raise ValueError("Duplicate source school URLs")
    files_checked = 0
    state_root = site / "states"
    # School-record mailing localities can generate pages beyond the Census inventory.
    k12_paths = list(state_root.glob("*/k12/index.html"))
    k12_paths.extend(state_root.glob("*/cities/*/k12/index.html"))
    for file in k12_paths:
        route = file.relative_to(site).as_posix()
        page = read_page(site, route, school_notes)
        check_canonical(page, route)
        parts = PurePosixPath(route).parts
        if len(parts) == 6 and parts[2] == "cities":
            key = f"{parts[1]}/{parts[3]}"
            note = city_notes.get(key)
            if note:
                destination = route
                editorial_page = page
                if key in college_topics:
                    destination = str(PurePosixPath(route).parent.parent / "colleges/index.html")
                    editorial_page = read_page(site, destination)
                    check_canonical(editorial_page, destination)
                    if editorial_page.noindex == (destination in sitemap):
                        raise ValueError(f"Sitemap and robots metadata disagree: {destination}")
                    if note["heading"] in page.headings:
                        raise ValueError(f"College topic appears on K–12 page: {route}")
                check_note(editorial_page, destination, note)
                for answer in note.get("additional_answers", []):
                    check_note(editorial_page, destination, answer)
        check_school_cards(page, route, school_notes, checked_school_notes)
        if page.noindex == (route in sitemap):
            raise ValueError(f"Sitemap and robots metadata disagree: {route}")
        discovered.update(page.links & school_links)
        files_checked += 1
    uncovered = sorted(school_links - discovered)
    if uncovered:
        raise ValueError(f"{len(uncovered)} school links missing; first: {uncovered[:8]}")
    if checked_school_notes.keys() != school_notes.keys():
        raise ValueError(f"Unrendered school notes: {sorted(school_notes.keys() - checked_school_notes)}")
    return {
        "states": len(states), "census_and_existing_localities": len(cities),
        "school_records_by_sector": dict(sector_counts), "school_source_links_found": len(discovered),
        "college_inventory_records": len(colleges), "checked_inventory_routes": len(expected),
        "verified_state_notes": len(state_notes), "verified_capital_notes": len(capital_notes),
        "regional_city_notes": len(city_notes) - len(capital_notes), "verified_school_notes": len(checked_school_notes),
        "verified_college_canonicals": len(colleges), "checked_k12_pages": files_checked, "sitemap_destinations": len(sitemap),
    }


def build_revisions():
    """GitHub builds PR merge commits; researchers resume from the source branch head."""
    built = os.environ.get("GITHUB_SHA")
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    event = read_json(Path(event_path)) if event_path else {}
    return {"commit": built, "source_head_sha": event.get("pull_request", {}).get("head", {}).get("sha") or built}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("site", "cities", "schools", "report"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    colleges = read_json(args.site / "content/college_inventory_nationwide.json")
    result = verify(args.site, read_json(args.cities), read_json(args.schools), colleges)
    result.update(build_revisions())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("### Verified directory coverage\n")
    print(f"- {result['states']:,} states and {result['census_and_existing_localities']:,} source localities")
    print(f"- {result['school_source_links_found']:,} K–12 school records and {result['college_inventory_records']:,} IPEDS college records")
    print(f"- {result['sitemap_destinations']:,} sitemap destinations")


if __name__ == "__main__":
    main()
