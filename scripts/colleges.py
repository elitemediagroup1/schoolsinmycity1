"""Build Schools In My City's degree-granting institution directory from NCES HD2024.

Run with --archive HD2024.zip --root SOURCE --out STAGED_SITE. The output site
must already contain the existing static site. The inventory is pegged to the
2024–25 IPEDS directory; an open status is always attributed to that vintage.
"""
import argparse
import csv
import html
import io
import json
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from render_college_guides import load_profiles, render_guide, verify_guide
from school_status import attach_status_reviews, status_label, status_section

ORIGIN = "https://schoolsinmycity.com"
MEDAILLE_ARCHIVE = Path("colleges/new-york/medaille-university/index.html")
MEDAILLE_CLOSURE_DATE = "2023-08-31"
MEDAILLE_CLOSURE_SOURCE = "https://www.nysed.gov/college-university-evaluation/medaille-university-closure-information"
DIRECTORY = "https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx?gotoReportId=7&amp;year=2024"
STATES = dict(line.split(":", 1) for line in (
    "AL:Alabama|AK:Alaska|AZ:Arizona|AR:Arkansas|CA:California|CO:Colorado|CT:Connecticut|DE:Delaware|FL:Florida|GA:Georgia|HI:Hawaii|ID:Idaho|IL:Illinois|IN:Indiana|IA:Iowa|KS:Kansas|KY:Kentucky|LA:Louisiana|ME:Maine|MD:Maryland|MA:Massachusetts|MI:Michigan|MN:Minnesota|MS:Mississippi|MO:Missouri|MT:Montana|NE:Nebraska|NV:Nevada|NH:New Hampshire|NJ:New Jersey|NM:New Mexico|NY:New York|NC:North Carolina|ND:North Dakota|OH:Ohio|OK:Oklahoma|OR:Oregon|PA:Pennsylvania|RI:Rhode Island|SC:South Carolina|SD:South Dakota|TN:Tennessee|TX:Texas|UT:Utah|VT:Vermont|VA:Virginia|WA:Washington|WV:West Virginia|WI:Wisconsin|WY:Wyoming"
).split("|"))
# Existing editorial names whose canonical NCES campus names or namesakes differ.
LEGACY_IDS = {
    "Baruch College": "190512", "Brooklyn College": "190549",
    "College of Mount Saint Vincent": "193399", "Cooper Union": "190372",
    "CUNY College of Staten Island": "190558", "Hobart and William Smith Colleges": "191630",
    "Manhattan College": "192703", "Marist College": "192819", "St. John's University": "195809",
    "SUNY Albany": "196060", "SUNY Empire State University": "196264",
    "SUNY Environmental Science and Forestry": "196103", "SUNY Fredonia": "196158",
    "SUNY New Paltz": "196176", "SUNY Purchase College": "196219",
    "College of Saint Elizabeth": "186618", "Fairleigh Dickinson University": "184603",
    "William Paterson University": "187444", "Rowan College of South Jersey": "184791",
    "Union College of Union County, NJ": "187198", "Embry-Riddle Aeronautical University": "133553",
    "Florida A&M University": "133650", "Keiser University": "135081",
    "St. Johns River State College": "137281", "Berkeley College": "183789",
}
CONTROL = {"1": "public", "2": "private nonprofit", "3": "private for-profit"}
LEVEL = {"1": "four-year or above", "2": "at least two but fewer than four years", "3": "fewer than two years"}
LOCALES = {
    "11":"large city","12":"midsize city","13":"small city",
    "21":"suburb of a large city","22":"suburb of a midsize city","23":"suburb of a small city",
    "31":"fringe town","32":"distant town","33":"remote town",
    "41":"fringe rural area","42":"distant rural area","43":"remote rural area",
}
SIZE = {"1":"under 1,000", "2":"1,000 to 4,999", "3":"5,000 to 9,999",
        "4":"10,000 to 19,999", "5":"20,000 or more"}
RESOURCES = {"website":"WEBADDR","admissions":"ADMINURL","aid":"FAIDURL","calculator":"NPRICURL","access":"DISAURL"}
LABELS = {"website":"Institution website","admissions":"Admissions","aid":"Financial aid",
          "calculator":"Net price calculator","access":"Accessibility services"}

def slug(value):
    text = unicodedata.normalize("NFKD", value.replace("&", " and ")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")

def external(value):
    value = value.strip()
    if not value or any(ord(c) < 32 for c in value):
        return ""
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        if parts.scheme in {"http", "https"} and parts.hostname and "." in parts.hostname and not parts.username:
            return value.replace(" ", "%20")
    except ValueError:
        pass
    return ""

def load_rows(archive):
    path = Path(archive)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as data:
            files = [n for n in data.namelist() if Path(n).name.lower() == "hd2024.csv"]
            if len(files) != 1:
                raise ValueError("Expected exactly one hd2024.csv in NCES archive")
            raw = data.read(files[0])
    else:
        raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    reader = csv.DictReader(io.StringIO(text))
    required = {"UNITID","INSTNM","STABBR","CITY","ADDR","ZIP","COUNTYNM","CONTROL","DEGGRANT",
                "CYACTIVE","OPENPUBL","ICLEVEL","INSTSIZE","LOCALE","IALIAS",*RESOURCES.values()}
    if missing := required.difference(reader.fieldnames or ()):
        raise ValueError(f"Missing HD2024 columns: {sorted(missing)}")
    return [r for r in reader if r["STABBR"] in STATES and r["DEGGRANT"] == r["OPENPUBL"] == r["CYACTIVE"] == "1"]

def import_directory(archive, existing=()):
    rows = sorted(load_rows(archive), key=lambda r: r["UNITID"])
    aliases = defaultdict(set)
    for r in rows:
        for name in [r["INSTNM"], *r["IALIAS"].split(";")]:
            if name.strip():
                aliases[(STATES[r["STABBR"]], slug(name.strip()))].add(r["UNITID"])
    reserved = {r["path"] for r in existing}
    preserved = {}
    for old in existing:
        key = (old["state"], slug(old["name"]))
        ids = aliases.get(key, set())
        if len(ids) == 1:
            unitid = next(iter(ids))
        else:
            unitid = LEGACY_IDS.get(old["name"])
        if unitid:
            if unitid in preserved:
                raise ValueError(f"Multiple legacy profiles mapped to {unitid}")
            preserved[unitid] = old["path"]
    records = []
    seen = set()
    for r in rows:
        code, unitid, name = r["STABBR"], r["UNITID"], r["INSTNM"].strip()
        if not re.fullmatch(r"[0-9]+", unitid) or unitid in seen or not name:
            raise ValueError(f"Invalid institution identifier or name: {unitid}")
        seen.add(unitid)
        state = STATES[code]
        state_slug = slug(state)
        base = f"colleges/{state_slug}/{slug(name)}"
        path = preserved.get(unitid)
        if not path:
            path = f"{base}/index.html"
            if path in reserved:
                path = f"{base}-{unitid}/index.html"
            if path in reserved:
                raise ValueError(f"Duplicate college route: {path}")
        if not path.startswith(f"colleges/{state_slug}/"):
            raise ValueError(f"Legacy match belongs to different state: {unitid}")
        reserved.add(path)
        records.append({
            "unitid":unitid, "name":name, "city":r["CITY"].strip(), "state":state, "stateCode":code,
            "stateSlug":state_slug, "path":path, "canonical":ORIGIN + "/" + path.removesuffix("index.html"),
            "source":"https://nces.ed.gov/collegenavigator/?id=" + unitid, "vintage":"IPEDS HD2024 (2024–25)",
            "street":r["ADDR"].strip(),"zip":r["ZIP"].strip(),"county":r["COUNTYNM"].strip(),
            "control":CONTROL.get(r["CONTROL"],""),"level":LEVEL.get(r["ICLEVEL"],""),
            "setting":LOCALES.get(r["LOCALE"],""),"size":SIZE.get(r["INSTSIZE"],""),
            "resources":{k:url for k,col in RESOURCES.items() if (url := external(r[col]))},
        })
    return sorted(records, key=lambda r:(r["state"],r["city"].casefold(),r["name"].casefold(),r["unitid"]))

esc = html.escape

def link(url, label):
    return f'<a href="{esc(url)}">{esc(label)}</a>'

def metadata(obj):
    return '<script type="application/ld+json">' + json.dumps(obj,ensure_ascii=False).replace("<","\\u003c") + '</script>'

def page(title, description, canonical, content, schema="", *, campus=False):
    main_class = "campus-profile" if campus else "wrap"
    if campus:
        schema += '<link rel="stylesheet" href="/assets/campus-profile.css">'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | Schools In My City</title><meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}"><meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}"><meta property="og:url" content="{esc(canonical)}">
<link rel="stylesheet" href="/assets/styles.css">{schema}</head><body class="school-hub-page premium-school-hub">
<header><div class="wrap nav"><a class="brand" href="/index.html"><img src="/assets/schools-logo-transparent.png" alt="Schools In My City"></a><button class="menu-btn" onclick="document.body.classList.toggle('nav-open')">Menu</button><nav><a href="/k12.html">K–12</a><a href="/college.html">College</a><a href="/services.html">Services</a><a href="/states/index.html">States</a><a href="/guides.html">Guides</a><a class="btn" href="/blueprint.html">My Student Blueprint</a></nav></div></header>
<main class="{main_class}">{content}</main><footer><div class="wrap"><a href="/editorial-standards.html">Editorial standards</a> · <a href="/contact.html">Contact</a></div></footer></body></html>'''

def college_schema(r):
    name, city, code = (r[k] for k in ("name","city","stateCode"))
    schema = {"@context":"https://schema.org","@type":"CollegeOrUniversity","name":name,
              "url":r["canonical"],"address":{"@type":"PostalAddress","addressLocality":city,
              "addressRegion":code,"addressCountry":"US"}}
    if r["street"]:
        schema["address"]["streetAddress"] = r["street"]
    if r["zip"]:
        schema["address"]["postalCode"] = r["zip"]
    if "website" in r["resources"]:
        schema["sameAs"] = r["resources"]["website"]
    return metadata(schema)

def campus_location(record, guide):
    """Use a cited same-state move for visits and schema, keeping IPEDS keys intact."""
    if "visit_address" not in guide:
        return record
    addr = guide["visit_address"]
    if (not isinstance(addr, dict) or set(addr) != {"street", "city", "zip", "source"}
            or not all(isinstance(v, str) and v.strip() for v in addr.values())
            or not re.fullmatch(r"[0-9]{5}(?:-[0-9]{4})?", addr["zip"])
            or addr["source"] not in {url for _, url in guide["sources"]}):
        raise ValueError(f'Invalid campus address or citation for {record["unitid"]}')
    return {**record, **{key: addr[key] for key in ("city","street","zip")},
            "location_source": addr["source"]}


def render_profile(r, distinguish=False, *, guide=False, question=None):
    name, city, state, code = (r[k] for k in ("name","city","state","stateCode"))
    address = ", ".join(x for x in (r["street"], city, (code+" "+r["zip"]).strip()) if x)
    state_url = "/colleges/"+r["stateSlug"]+"/"
    facts = {"Institution type":r["control"],"Institution level":r["level"],"Campus setting":r["setting"],
             "Reported student population":r["size"]}
    fact_list = '<dl>' + ''.join(f'<dt>{esc(k)}</dt><dd>{esc(v)}</dd>' for k,v in facts.items() if v) + '</dl>'
    if review := r.get("status_review"):
        title = name + " – " + status_label(review)
        body = (f'<nav class="breadcrumb" aria-label="Breadcrumb">{link("/college.html","College")} / '
                f'{link(state_url,state)} / {esc(name)}</nav><h1>{esc(name)}</h1>'
                + status_section(review, "h2")
                + f'<section><h2>Historical federal directory record</h2><p>IPEDS listed {esc(name)} '
                  f'at {esc(address)} in 2024–25. Its institution ID is {esc(r["unitid"])}.</p>'
                + fact_list
                + f'<p>{link(r["source"], "NCES College Navigator record")} · '
                + f'{link(state_url,"Explore other college records in "+state)}</p></section>')
        schema = metadata({"@context":"https://schema.org","@type":"WebPage","name":title,
                           "description":review["reason"],"url":r["canonical"],"citation":review["source_urls"]})
        return page(title,review["reason"],r["canonical"],body,schema)
    intro = f'{name} is in {city}, {state}.'
    if r["control"]:
        intro = f'{name} is a {r["control"]} institution in {city}, {state}.'
    if r["size"] and r["street"] and not r.get("location_source"):
        intro += f' The 2024–25 IPEDS directory lists {" ".join(r["street"].split())} and reports enrollment of {r["size"]} students.'
    description = intro
    title = f"{name} in {city}, {code}"
    if distinguish:
        location = " ".join((r["street"] or "").split()) or "IPEDS " + r["unitid"]
        title = f"{name} | {location}, {city}, {code}"
        description = f"The 2024–25 IPEDS record for {name} lists {address}. Confirm the teaching location before visiting."
    words = [w for w in name.split() if w.lower() not in ("the", "of", "at", "and", "&")]
    initials = "".join(w[0] for w in words[:2]).upper() or name[:1]
    tags = [r["setting"], r["size"] + " students" if r["size"] else ""]
    if distinguish:
        tags.append("IPEDS " + r["unitid"])
    jump = '<a class="profile-jump" href="#school-story">Read the college guide ↓</a>' if guide else ""
    # Surface the campus editor's question ahead of the generic visit tip.
    if question:
        target = "#school-story" if guide else "#campus-answer"
        teaser = (f'<span class="pill">Campus question</span><p>{esc(question)}</p>'
                  f'<a href="{target}">Read the answer ↓</a>')
    else:
        teaser = ('<span class="pill">Rori’s visit tip</span>'
                  f'<p>Ask for a first-term schedule in your major. Could you get to the earliest class in {esc(city)} '
                  'and still make it home after the last one?</p>')
    chips = "".join(f"<span>{esc(tag)}</span>" for tag in tags if tag)
    body = f'''<section class="school-hub-hero premium-profile-hero">
      <div class="wrap profile-grid">
        <div class="school-identity-panel">
          <div class="breadcrumb" role="navigation" aria-label="Breadcrumb">{link("/college.html","College")} / {link(state_url,state)}</div>
          <div class="school-kicker">
            <div class="official-logo-box" aria-hidden="true"><span class="school-logo-text">{esc(initials)}</span></div>
            <div class="school-kicker-text"><small>{esc(r["control"] or "College profile")}</small>
              <strong>{esc(city)}, {esc(state)}</strong></div>
          </div>
          <h1>{esc(name)}</h1>
          <div class="school-meta-row">{chips}</div>
          {jump}
          <div class="school-actions"><a class="btn" href="/blueprint.html">Build My Shortlist</a>
            <a class="btn alt" href="/rori.html">Ask Rori</a></div>
        </div>
        <aside class="visit-card">
          <img src="/assets/college-campus-advising.webp" width="1400" height="788" alt="">
          <div>{teaser}
          <a href="#campus-facts">See campus details ↓</a></div>
        </aside>
      </div>
    </section>'''
    county = f' · {esc(r["county"])}' if r["county"] else ""
    label = f'<span class="pill">2024–25 IPEDS{county}</span>'
    if "location_source" in r:
        label = '<span class="pill">Campus visit</span>'
        label += f'<p>{link(r["location_source"], "Current campus directions")}</p>'
        fact_list = f'<p>2024–25 IPEDS data</p>{fact_list}'
    body += (f'<section class="wrap" id="campus-facts">{label}'
             f'<h2>Where is {esc(name)}?</h2><p><strong>{esc(address)}</strong></p>'
             '<p>Confirm the building and entrance with the school before you visit.</p>'
             '<h2>Campus at a glance</h2>' + fact_list + '</section>')
    body += '<section class="wrap"><h2>Plan your next step</h2><ul>'
    seen = set()
    for k,url in r["resources"].items():
        if url not in seen:
            body += f'<li>{link(url,LABELS[k])}</li>'
            seen.add(url)
    body += f'<li>{link(r["source"],"NCES College Navigator profile")}</li></ul>'
    body += f'<p>Source: <a href="{DIRECTORY}">NCES IPEDS 2024–25 institutional directory</a>, institution {esc(r["unitid"])}. Confirm current programs and deadlines directly with the institution.</p></section>'
    return page(title,description,r["canonical"],body,college_schema(r), campus=True)

def legacy_profile(original, record):
    pattern = r"""<script\b[^>]*type=["']application/ld\+json["'][^>]*>(.*?)</script>"""
    def verified(match):
        try:
            item = json.loads(match[1])
        except ValueError:
            return match[0]
        if isinstance(item, dict) and item.get("@type") == "CollegeOrUniversity":
            return college_schema(record)
        return match[0]
    return re.sub(pattern, verified, original, flags=re.I | re.S)

def visit_questions(record):
    items = []
    resources = record["resources"]
    if record["street"]:
        items.append(f"Will my first required classes meet at the listed address? Ask for a sample weekly schedule with building names before testing the commute.")
    if resources.get("calculator"):
        calc = link(resources["calculator"], "net price calculator for "+record["name"])
        items.append(f"Which costs will I pay outside the tuition bill? Use the {calc} and mark any housing, travel or supply estimates that differ from your plans.")
    if resources.get("access") and resources["access"] != resources.get("website"):
        office = link(resources["access"], "accessibility services at "+record["name"])
        items.append(f"How do I arrange a visit that follows my actual class route? Contact {office} with your planned buildings and the time between classes.")
    if record["level"] == LEVEL["2"]:
        items.append("If I plan to transfer, which classes count toward my intended major? Ask the receiving department to review course numbers before registration.")
    if not items:
        return ""
    return ('<section class="wrap"><h2>What should I check before visiting '+esc(record["name"])+'?</h2><ul>'
            + ''.join('<li>'+item+'</li>' for item in items)+'</ul></section>')


def insert_college_section(content, section, after_lede=False):
    main = re.search(r'<main\b[^>]*>(.*?)</main\s*>', content, re.I | re.S)
    if main:
        point = main.end(1)
        if after_lede and '<main class="campus-profile">' in content:
            point = main.start(1) + main[1].index('</section>') + len('</section>')
        elif after_lede:
            lede = re.search(r'<p\b[^>]*\bclass=["\'][^"\']*\badvisor-lede\b[^"\']*["\'][^>]*>.*?</p>',
                             main[1], re.I | re.S)
            if lede:
                point = main.start(1) + lede.end()
    else:
        # Older authored profiles may use sections without a main landmark.
        footer = re.search(r'<footer\b', content, re.I)
        if not footer:
            raise ValueError("Missing college profile section placement")
        point = footer.start()
    return content[:point] + section + content[point:]

def nearby_section(record, neighbors):
    peers = [r for r in neighbors if r["unitid"] != record["unitid"] and not r.get("status_review")]
    if not peers:
        return ""
    peers.sort(key=lambda r: (r["level"] != record["level"], r["control"] != record["control"], r["name"].casefold()))
    rows = []
    for peer in peers[:4]:
        facts = ", ".join(x for x in (peer["street"],peer["control"],peer["level"],("reported enrollment: "+peer["size"]) if peer["size"] else "") if x)
        rows.append("<li>"+link("/"+peer["path"].removesuffix("index.html"),peer["name"])+" · "+esc(facts)+"</li>")
    return '<section class="wrap"><h2>Other colleges listed in '+esc(record["city"])+'</h2><ul>'+''.join(rows)+'</ul></section>'

def directory_section(state, records):
    by_city = defaultdict(list)
    for r in records:
        by_city[r["city"]].append(r)
    top = sorted(by_city, key=lambda city: (-len(by_city[city]), city.casefold()))[:2]
    highlights = " and ".join(f"{esc(city)} ({len(by_city[city])})" for city in top)
    body = (f'<section class="wrap" id="ipeds-institutions"><h2>Degree-granting institutions in {esc(state)} by city</h2>'
            f'<p>Start with {highlights} for the largest groups of college listings by mailing city in {esc(state)}. '
            f'The 2024–25 NCES directory includes {len(records):,} degree-granting institutions open to the public across {len(by_city):,} mailing cities here. '
            'Check the address for your program before comparing commute times.</p>')
    for city,group in by_city.items():
        body += '<h3>'+esc(city)+'</h3><ul>'
        names = [r["name"].casefold() for r in group]
        for r in group:
            label = r["name"]
            if names.count(label.casefold()) > 1:
                label += " — " + (" ".join((r["street"] or "").split()) or "IPEDS "+r["unitid"])
            if review := r.get("status_review"):
                label += " – " + status_label(review)
            body += '<li>'+link("/"+r["path"].removesuffix("index.html"),label)+'</li>'
        body += '</ul>'
    return body+'</section>'

def remove_recruitment_card(content, path):
    path = re.escape(path)
    return re.sub(
        rf'<a\b(?=[^>]*\bclass="[^"]*\ball-college-card\b)(?=[^>]*\bhref="(?:\.\./|/)*{path}")[^>]*>.*?</a>',
        "", content, flags=re.S,
    )

def restore_landmarks(markup):
    if not re.search(r"<main\b", markup, re.I) and "</header>" in markup and "<footer" in markup:
        markup = markup.replace("</header>", "</header><main>", 1).replace("<footer", "</main><footer", 1)
    # Legacy hero cards sometimes skip straight from the page heading to h3.
    return re.sub(r"(</h1>(?:(?!<h[1-6]\b).)*?)<h3>(.*?)</h3>", r"\1<h2>\2</h2>", markup, count=1, flags=re.S)


def remove_medaille_recruitment_card(content):
    return remove_recruitment_card(content, MEDAILLE_ARCHIVE.as_posix())

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    existing = json.loads((args.root/"content/college_inventory_three_state.json").read_text())
    records = import_directory(args.archive, existing)
    attach_status_reviews(records, args.root/"content/college-status-review.json", lambda r: r["unitid"])
    profiles = load_profiles(args.root, records)
    notes_file = args.root / "content/college-local.json"
    editorial = json.loads(notes_file.read_text(encoding="utf-8")) if notes_file.exists() else {}
    unknown = editorial.keys() - {r["unitid"] for r in records}
    if unknown:
        raise ValueError(f"College notes have unknown IPEDS identifiers: {sorted(unknown)}")
    if {r["stateCode"] for r in records} != set(STATES):
        raise ValueError("Incomplete state coverage in IPEDS directory")
    groups = defaultdict(list)
    cities = defaultdict(list)
    campus_names = Counter(r["name"].casefold() for r in records)
    for record in records:
        location = campus_location(record, profiles.get(record["unitid"], {}))
        cities[(location["stateCode"],location["city"].casefold())].append(location)
    for r in records:
        p = args.out/r["path"]
        p.parent.mkdir(parents=True,exist_ok=True)
        original = args.root/r["path"]
        if original.exists() and not r.get("status_review"):
            output = restore_landmarks(legacy_profile(original.read_text(encoding="utf-8"),r))
            address = ", ".join(v for v in (r["street"],r["city"],r["stateCode"]+" "+r["zip"]) if v)
            note = '<section class="wrap"><h2>Federal directory record</h2><p>The 2024–25 NCES institutional directory lists '+esc(r["name"])+' at '+esc(address)+'. '+link(r["source"],"View the College Navigator record")+'.</p></section>'
            output = insert_college_section(output, note)
        else:
            peers = cities[(r["stateCode"],r["city"].casefold())]
            namesake = any(peer["unitid"] != r["unitid"] and peer["name"].casefold() == r["name"].casefold()
                           for peer in peers)
            guide = profiles.get(r["unitid"], {})
            has_guide = isinstance(guide.get("sections"), dict)
            question = guide["question"] if has_guide else editorial.get(r["unitid"], {}).get("heading")
            location = campus_location(r, guide)
            output = render_profile(location, namesake, guide=has_guide, question=question)
        profile = profiles.get(r["unitid"])
        original_guide = profile and isinstance(profile["sections"], list)
        if original_guide and r["unitid"] not in editorial:
            raise ValueError("Original college guides require a sourced lead answer")
        if profile and not original_guide:
            output = render_guide(output, r, profile, original,
                                  namesake=campus_names[r["name"].casefold()] > 1)
        if r["unitid"] in editorial:
            note = editorial[r["unitid"]]
            if not all(isinstance(note.get(k),str) and note[k].strip()
                       for k in ("heading","text","source_label","source_url")):
                raise ValueError(f"Incomplete college note for {r['unitid']}")
            source = urlsplit(note["source_url"])
            if source.scheme != "https" or not source.hostname or source.username or source.password:
                raise ValueError(f"Invalid college editorial source for {r['unitid']}")
            section = (f'<section class="wrap"><h2>{esc(note["heading"])}</h2>'
                       f'<p>{esc(note["text"])}</p><p>{link(note["source_url"],note["source_label"])}</p></section>')
            if not original.exists() and (not profile or original_guide):
                section = section.replace('<section class="wrap">', '<section class="wrap" id="campus-answer">', 1)
            if original_guide:
                for item in profile["sections"]:
                    ref = urlsplit(item["source_url"])
                    if ref.scheme != "https" or not ref.hostname or ref.username or ref.password:
                        raise ValueError(f"Invalid profile citation at {route}")
                    section += (f'<section><h2>{esc(item["heading"])}</h2><p>{esc(item["text"])}</p>'
                                f'<p>{link(item["source_url"], item["source_label"])}</p></section>')
                section = (f'<div class="college-advice">{section}'
                           f'<p>Sources checked {esc(profile["checked"])}</p>'
                           '<div class="row-actions"><a class="btn" href="/blueprint.html">Build My Shortlist</a>'
                           '<a class="btn alt" href="/rori.html">Ask Rori</a></div></div>')
            output = insert_college_section(output, section, after_lede=not profile or original_guide)
        elif not profile and not r.get("status_review"):
            questions = visit_questions(r)
            if questions:
                output = insert_college_section(output, questions)
        local = campus_location(r, profile or {})
        peers = nearby_section(local, cities[(local["stateCode"],local["city"].casefold())])
        if peers:
            output = insert_college_section(output, peers)
        if not profile and not original.is_file() and r["unitid"] not in editorial and not r.get("status_review"):
            output = re.sub(r'<meta\b[^>]*\bname=["\']robots["\'][^>]*>', '', output, flags=re.I)
            output = output.replace('</head>', '<meta name="robots" content="noindex,follow"></head>', 1)
        r["indexable"] = not re.search(r'<meta\b[^>]*noindex[^>]*>', output, re.I)
        if profile:
            verify_guide(output, r["unitid"], profile)
        p.write_text(output,encoding="utf-8")
        groups[r["state"]].append(r)
    for state,group in groups.items():
        path = Path("colleges")/slug(state)/"index.html"
        source = args.root/path
        section = directory_section(state,group)
        if source.exists():
            original = source.read_text(encoding="utf-8")
            for r in group:
                if r.get("status_review"):
                    original = remove_recruitment_card(original, r["path"])
            if state == "New York" and (args.root/MEDAILLE_ARCHIVE).is_file():
                original = remove_medaille_recruitment_card(original)
                archive_url = "/" + MEDAILLE_ARCHIVE.as_posix().removesuffix("index.html")
                section += ('<section class="wrap"><h2>Closed college records</h2><p>'
                            + link(archive_url,"Medaille University closure and transcript information") + '</p></section>')
            if 'id="ipeds-institutions"' in original:
                raise ValueError("Use clean source site for directory rebuild")
            end = re.search(r"<footer\b|</body>",original,re.I)
            if not end:
                raise ValueError(f"Missing directory footer in {source}")
            output = original[:end.start()] + section + original[end.start():]
        else:
            title = "Colleges in "+state
            nav = '<nav class="breadcrumb">'+link("/college.html","College")+' / '+esc(state)+'</nav>'
            output = page(title, f"Find degree-granting institutions in {state} by city, with verified institutional directory details.",
                          ORIGIN+"/colleges/"+slug(state)+"/",nav+"<h1>"+esc(title)+"</h1>"+section)
        directory = {"@context":"https://schema.org","@type":"CollectionPage","name":"Colleges in "+state,
                     "url":ORIGIN+"/colleges/"+slug(state)+"/","about":{"@type":"State","name":state},
                     "mainEntity":{"@type":"ItemList","numberOfItems":len(group),
                     "itemListElement":[{"@type":"CollegeOrUniversity","name":r["name"],"url":r["canonical"]} for r in group]}}
        markup = json.dumps(directory,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
        output = output.replace("</head>",'<script type="application/ld+json">'+markup+'</script></head>',1)
        (args.out/path).write_text(restore_landmarks(output),encoding="utf-8")
    # This legacy route predates the closure and still receives directory links.
    archived = MEDAILLE_ARCHIVE
    if (args.root/archived).exists():
        title = "Medaille University closure information"
        description = "Medaille University in Buffalo closed on August 31, 2023. Find state guidance for former students."
        article = "<h1>"+title+"</h1><p>"+description+"</p><p>"+link(MEDAILLE_CLOSURE_SOURCE,"New York State guidance on transcripts and financial aid")+"</p><p>"+link("/colleges/new-york/","Explore other New York colleges")+"</p>"
        (args.out/archived).parent.mkdir(parents=True,exist_ok=True)
        canonical = ORIGIN+"/"+str(archived.parent)+"/"
        info = {"@context":"https://schema.org","@type":"WebPage","name":title,"description":description,
                "url":canonical,"citation":MEDAILLE_CLOSURE_SOURCE}
        markup = '<script type="application/ld+json">'+json.dumps(info)+'</script>'
        (args.out/archived).write_text(page(title,description,canonical,article,markup),encoding="utf-8")
    dest = args.out/"content/college_inventory_nationwide.json"
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(records,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(f"{len(records):,} colleges in {len(groups)} states")

if __name__ == "__main__":
    main()
