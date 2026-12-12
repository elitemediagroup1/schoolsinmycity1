"""Render the nationwide directory against the existing static site's templates."""
import argparse
from collections import Counter, defaultdict
from k12_directory import attach_school_notes, render_schools
from cities_support import support_copy
from render_college_guides import load_profiles
from colleges import remove_medaille_recruitment_card, remove_recruitment_card
from school_context import build_school_context
from school_status import attach_status_reviews, status_label, verify_status_updates
from html import escape
import hashlib
import json
import math
from pathlib import Path
import re
from textwrap import shorten
import unicodedata
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

BASE = "https://schoolsinmycity.com"
CATEGORIES = {
    "tutoring": ("Tutoring and academic support", "Bring a recent assignment and ask how the tutor would work through the part your child found difficult."),
    "iep-504-support": ("IEP and 504 support", "Ask your school for the name of the person who coordinates support meetings. Gather the current plan and one example of what happens during the school day."),
    "therapy-wellness": ("Therapy, speech and occupational therapy", "Ask who coordinates school-based support and whether an outside provider can communicate with that person with your permission."),
    "after-school-enrichment": ("After-school programs", "Start with dismissal time. Ask which campuses the program serves, who handles pickup, and what happens on early-release days."),
    "college-career-planning": ("College and career planning", "Bring a transcript and a short list of interests. Ask what your student can try this semester before choosing a program."),
    "transportation-wraparound-help": ("Transportation and wraparound help", "Give the transportation office the exact address, campus and dismissal time. Ask separately about the ride home from afternoon activities."),
}
SECTIONS = {"k12": "K–12 schools", "colleges": "Colleges", "services": "Student services"}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
CITY_EDITORIAL_BATCHES = ('capital', 'west', 'midwest', 'south', 'northeast')


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_city_notes(content_dir, states):
    """Key sourced city copy to existing routes, checking all batches before rendering."""
    routes = {f"{city['state_slug']}/{city['slug']}" for places in states.values() for city in places}
    notes, origins = {}, {}
    for batch in CITY_EDITORIAL_BATCHES:
        path = content_dir / f'{batch}-local.json'
        if not path.exists():
            continue

        def unique_keys(pairs):
            fields = {}
            for field, value in pairs:
                if field in fields:
                    raise ValueError(f"{path.name}: duplicate JSON key {field!r}")
                fields[field] = value
            return fields

        entries = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_keys)
        if not isinstance(entries, dict):
            raise ValueError(f"{path.name}: expected an object keyed by state/city")
        for route, entry in entries.items():
            if route not in routes:
                raise ValueError(f"{path.name}: unknown city route {route!r}")
            if route in notes:
                raise ValueError(f"{path.name}: city {route!r} also appears in {origins[route]}")
            if not isinstance(entry, dict):
                raise ValueError(f"{path.name}: expected a city note for {route!r}")
            additional = entry.get('additional_answers', [])
            if not isinstance(additional, list):
                raise ValueError(f"{path.name}: expected a list of additional answers for {route!r}")
            headings = set()
            for answer in [entry, *additional]:
                fields = ('heading', 'text', 'source_label', 'source_url')
                if not isinstance(answer, dict) or any(
                    not isinstance(answer.get(field), str) or not answer[field].strip()
                    for field in fields
                ):
                    raise ValueError(f"{path.name}: incomplete city answer for {route!r}")
                url = urlsplit(answer['source_url'])
                if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                    raise ValueError(f"{path.name}: invalid source_url for {route!r}")
                heading = ' '.join(answer['heading'].split()).casefold()
                if heading in headings:
                    raise ValueError(f"{path.name}: repeated city question for {route!r}")
                headings.add(heading)
            notes[route], origins[route] = entry, path.name
    topics = content_dir / 'city-college-topics.json'
    if topics.exists():
        for route in read_json(topics):
            if route not in notes:
                raise ValueError(f"College topic has no city note: {route}")
            notes[route]['topic'] = 'college'
    return notes


def ascii_words(value):
    decomposed = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return re.findall(r"[a-z0-9]+", decomposed.encode("ascii", "ignore").decode())


def key(value):
    return " ".join(ascii_words(value))


def safe_url(url):
    url = str(url or "")
    return url if urlsplit(url).scheme in {"http", "https"} and urlsplit(url).netloc else ""


def link(url, label):
    return f'<a href="{escape(url, quote=True)}">{escape(str(label))}</a>'


def section(title, body):
    return f'<section><div class="wrap"><h2>{escape(title)}</h2>{body}</div></section>'


def links(items):
    return '<ul>' + ''.join('<li>' + link(url, name) + '</li>' for url, name in items) + '</ul>'


def city_route(city):
    return f"/states/{city['state_slug']}/cities/{city['slug']}/"


def city_name(city):
    return city['name'] + ', ' + city['state']


def make_localities(cities, schools, colleges):
    by_state = defaultdict(list)
    by_name = defaultdict(set)
    routes = {}
    for city in cities:
        if not SLUG.fullmatch(city['state_slug']) or not SLUG.fullmatch(city['slug']):
            raise ValueError(f"Invalid place route for {city['name']}")
        route = city_route(city)
        if route in routes:
            raise ValueError(f"Duplicate place route {route}")
        routes[route] = city
        by_state[city['state']].append(city)
        for label in [city['name'], *city.get('aliases', [])]:
            if key(label):
                by_name[city['state'], key(label)].add(route)

    grouped = {'schools': defaultdict(list), 'colleges': defaultdict(list)}
    unmatched = {'schools': defaultdict(list), 'colleges': defaultdict(list)}
    for kind, records, state_field in [('schools', schools, 'state'), ('colleges', colleges, 'stateCode')]:
        for row in records:
            state, name = row[state_field], str(row.get('city') or '').strip()
            if state not in by_state:
                continue
            matches = by_name[state, key(name)]
            if not matches and key(name):
                seed = by_state[state][0]
                slug = '-'.join(ascii_words(name))
                place = dict(name=name.title() if name.isupper() else name, slug=slug, state=state,
                             state_slug=seed['state_slug'], postal=True)
                if city_route(place) in routes:
                    suffix = hashlib.sha256((state + key(name)).encode()).hexdigest()[:8]
                    place['slug'] += '-postal-' + suffix
                route = city_route(place)
                routes[route] = place
                by_state[state].append(place)
                matches.add(route)
            if len(matches) == 1:
                grouped[kind][next(iter(matches))].append(row)
            else:
                unmatched[kind][state].append(row)
    return by_state, grouped, unmatched


def local_note(note):
    if not note:
        return ''
    return section(note['heading'], '<p>' + escape(note['text']) + '</p><p>'
                   + link(note['source_url'], note['source_label']) + '</p>')


def school_list(rows, context):
    if not rows:
        return ''
    guidance = ''
    if any((row['sector'],row['id']) in context for row in rows):
        guidance = ('<p>Campus comparisons use grade spans and addresses reported to NCES for the same school year. '
                    'Ask the district which public school serves your address, or ask a private school about its admissions process.</p>')
    return '<div class="wrap">' + render_schools(rows, context) + guidance + '</div>'


def college_list(rows):
    return section('Colleges listed at local addresses', links(
        ('/' + row['path'].lstrip('/').removesuffix('index.html'),
         row['name'] + (' – ' + status_label(row['status_review']) if row.get('status_review') else ''))
        for row in sorted(rows, key=lambda r: r['name'].casefold()))) if rows else ''


def city_directory(places, topic):
    groups = defaultdict(list)
    for place in places:
        letter = next(iter(ascii_words(place['name'])), 'other')[0].upper()
        groups[letter].append((city_route(place)+topic+'/', place['name']))
    if len(places) < 40:
        return section('Browse by city or mailing locality',links(
            (city_route(place)+topic+'/', place['name']) for place in places))
    jump = ' · '.join(link(f'#directory-{letter}', letter) for letter in sorted(groups))
    body = f'<nav aria-label="Cities by first letter">{jump}</nav>'
    for letter, entries in sorted(groups.items()):
        body += f'<h3 id="directory-{letter}">{letter}</h3>' + links(entries)
    return section('Browse by city or mailing locality',body)


def state_name(slug):
    return ' '.join(part.capitalize() for part in slug.split('-'))


def append_to_main(markup, addition):
    """Place directory content and the existing page heading inside one main landmark."""
    # Older templates label one grid column as main, leaving the h1 and sources outside.
    markup = re.sub(r'(<div class="(?:wrap advocate-layout|k12-search-layout)">)<main>(.*?)</main>',
                    r'\1<div class="directory-copy">\2</div>', markup, flags=re.S)
    if '</main>' in markup:
        return markup.replace('</main>', addition + '</main>', 1)
    start = markup.index('</header>') + len('</header>')
    end = markup.find('<button aria-label="Ask Rori"', start)
    if end < 0:
        end = markup.index('<footer', start)
    return (markup[:start] + '<main class="directory-page-main">' + markup[start:end]
            + addition + '</main>' + markup[end:])


class Directory:
    def __init__(self, root, output):
        self.root, self.output = root, output
        self.sitemap = set()
        self.excluded = set()
        template = (root / 'states/index.html').read_text()
        self.header = self.chrome(template, '<header>', '</header>')
        self.footer = self.chrome(template, '<button aria-label="Ask Rori"', '</body>')
        self.count = 0

    @staticmethod
    def chrome(template, start, end):
        result = template[template.index(start):template.index(end, template.index(start)) + len(end)]
        return re.sub(r'(href|src)="\.\./', r'\1="/', result)

    def write(self, route, title, answer, parts, crumbs, indexed=True, preserve=True, lead_note=None):
        relative = route.strip('/') + '/index.html'
        path = self.output / relative
        original = self.root / relative
        page_title = title + ' | Schools In My City'
        canonical = BASE + route
        body = ''.join(parts)
        if preserve and original.is_file():
            content = original.read_text()
            # Replace the import-ready dummy school search when real records exist.
            if 'class="school-results"' in body:
                content = re.sub(r'<aside class="k12-search-card" data-school-directory=""[^>]*>.*?</aside>', '', content, flags=re.S)
            content = append_to_main(content, local_note(lead_note) + body)
            indexed = not re.search(r'<meta\b[^>]*noindex[^>]*>', content, re.I)
        else:
            meta = 'index,follow' if indexed else 'noindex,follow'
            trail = ' › '.join(link(url, label) for url, label in crumbs)
            elements = [{'@type': 'ListItem', 'position': i, 'name': label, 'item': BASE + url}
                        for i, (url, label) in enumerate([*crumbs, (route, title)], 1)]
            if lead_note:
                introduction = ('<h2>' + escape(lead_note['heading']) + '</h2><p class="lede">'
                                + escape(lead_note['text']) + '</p><p>'
                                + link(lead_note['source_url'], lead_note['source_label']) + '</p>')
                body = section('About the directory listings', '<p>' + escape(answer) + '</p>') + body
                answer = lead_note['text']
            else:
                introduction = '<p class="lede">' + escape(answer) + '</p>'
            schema = {'@context':'https://schema.org','@graph':[
                {'@type':'CollectionPage','name':title,'description':answer,'url':canonical},
                {'@type':'BreadcrumbList','itemListElement':elements}]}
            schema_json = json.dumps(schema, ensure_ascii=False).replace('<', r'\u003c')
            e_title = escape(page_title)
            description = escape(shorten(answer, width=200, placeholder="…"))
            content = f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e_title}</title><meta name="description" content="{description}"><link rel="canonical" href="{canonical}">
<meta name="robots" content="{meta}"><meta property="og:title" content="{e_title}"><meta property="og:description" content="{description}">
<meta property="og:url" content="{canonical}"><meta property="og:type" content="website"><link rel="stylesheet" href="/assets/styles.css">
<script type="application/ld+json">{schema_json}</script></head><body>{self.header}<main><section class="hero"><div class="wrap">
<nav aria-label="Breadcrumb">{trail}</nav><h1>{escape(title)}</h1>{introduction}</div></section>{body}</main>{self.footer}</html>'''
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        (self.sitemap if indexed else self.excluded).add(canonical)
        self.count += 1

    def finish_sitemap(self, colleges):
        def import_map(path):
            document = ET.parse(path).getroot()
            for node in document.findall(f'.//{{{SITEMAP_NS}}}loc'):
                if document.tag.endswith('sitemapindex'):
                    import_map(self.root / urlsplit(node.text).path.lstrip('/'))
                else:
                    self.sitemap.add(node.text)
        import_map(self.root / 'sitemap.xml')
        self.sitemap.update(BASE+'/colleges/'+state+'/' for state in {row['stateSlug'] for row in colleges})
        self.sitemap.update(BASE + '/' + row['path'].lstrip('/').removesuffix('index.html') for row in colleges)
        self.excluded.update(BASE + '/' + row['path'].lstrip('/').removesuffix('index.html')
                             for row in colleges if not row.get('indexable', True))
        locations = sorted(self.sitemap - self.excluded)
        def write_xml(name, tag, child, values):
            document = ET.Element(tag, xmlns=SITEMAP_NS)
            for value in values:
                ET.SubElement(ET.SubElement(document, child), 'loc').text = value
            ET.ElementTree(document).write(self.output / name, encoding='utf-8', xml_declaration=True)
        if len(locations) <= 45000:
            write_xml('sitemap.xml','urlset','url',locations)
            return
        names = []
        for start in range(0, len(locations), 45000):
            filename = f'sitemap-directory-{start // 45000 + 1}.xml'
            write_xml(filename, 'urlset', 'url', locations[start:start+45000])
            names.append(BASE + '/' + filename)
        write_xml('sitemap.xml','sitemapindex','sitemap',names)


def nearby_options(places, listings):
    # Use Census reference points only; postal localities don't have a verified centroid.
    buckets = defaultdict(list)
    for place in places:
        if place.get('latitude') is not None and any(not r.get('status_review') for r in listings.get(city_route(place), [])):
            pos = (math.floor(place['latitude']), math.floor(place['longitude']))
            buckets[pos].append(place)
    nearby = {}
    for place in places:
        if place.get('latitude') is None:
            continue
        lat, lon = place['latitude'], place['longitude']
        options = []
        for y in range(math.floor(lat)-1, math.floor(lat)+2):
            for x in range(math.floor(lon)-2, math.floor(lon)+3):
                for candidate in buckets.get((y,x), []):
                    if candidate['slug'] == place['slug']:
                        continue
                    # Used only to order reasonably close alternatives, never as travel mileage.
                    delta = math.hypot(candidate['latitude']-lat,
                                       (candidate['longitude']-lon)*math.cos(math.radians(lat)))
                    if delta < 0.65:
                        options.append((delta, candidate['slug'], candidate))
        nearby[place['slug']] = [item[2] for item in sorted(options)[:3]]
    return nearby


def nearby_section(options, topic, community):
    if not options:
        return ''
    title = 'Other communities with school listings' if topic == 'k12' else 'Other communities with college campuses'
    return section(title, '<p>If you can travel beyond ' + escape(community) + ', compare these nearby communities. '
                   'Check the trip from home and confirm enrollment options with the school.</p>'
                   + links((city_route(city)+topic+'/', city['name']) for city in options))


def fact_name(value):
    value = str(value or '').strip()
    if len(value) > 4 and value.isupper():
        return value.title()
    return value


def school_opening(city, schools, nearby):
    name = city['name']
    if not schools:
        answer = f'No K–12 school in the source directories lists {name}, {city["state"]}, as its address.'
        if nearby:
            labels = ' and '.join(place['name'] for place in nearby[:2])
            verb = 'has' if len(nearby) == 1 else 'have'
            return answer + f' For your next search, {labels} also {verb} school listings in this part of the state. Ask the district which campus serves your street.'
        return answer + ' Use the statewide directory to look up a neighboring mailing address or ask the district about your home address.'
    campuses = sorted(schools, key=lambda r: (not bool(r.get('grade_low') and r.get('grade_high')),
                                                r['sector'] != 'Public', r['name'].casefold()))
    example = campuses[0]
    campus = fact_name(example['name'])
    district = fact_name(example.get('district'))
    low, high = example.get('grade_low'), example.get('grade_high')
    if low and high:
        grades = f'grade {low}' if low == high else f'grades {low} through {high}'
        first = f'{campus} in {name} lists {grades}' + (f' in {district}.' if district else '.')
    elif district:
        first = f'If you’re looking at {campus} in {name}, start with {district}, the district listed in its school record.'
    elif example.get('street'):
        first = f'You’ll find {campus} at {fact_name(example["street"])} in the school directory for {name}.'
    else:
        first = f'{campus} lists a {name} address in the national school directory.'
    counties = sorted({fact_name(row['county']) for row in schools if row.get('county')})
    zips = sorted({row['zip'] for row in schools if row.get('zip')})
    other = next((r for r in campuses[1:] if r['sector'] != example['sector']), None)
    if len(counties) > 1:
        second = f'Schools using this mailing locality have addresses in more than one county, including {counties[0]} and {counties[1]}. Confirm the district for your street before scheduling a visit.'
    elif other:
        second = f'If you’re also considering a {other["sector"].lower()} school, {fact_name(other["name"])} is one local listing to compare.'
    elif len(zips) > 1:
        second = f'The local listings span {len(zips)} ZIP codes, including {zips[0]} and {zips[-1]}. Check the campus address and the trip from home when comparing schools.'
    elif nearby:
        second = f'For another place to look, the directory also lists schools in nearby {nearby[0]["name"]}. Confirm public school assignment with the district before you plan a transfer.'
    else:
        second = 'For public school assignment, give the district your home address before you schedule a visit.'
    counts = Counter(row['sector'] for row in schools)
    quantity = ' and '.join(f'{n:,} {sector.lower()}' for sector,n in sorted(counts.items()))
    return f'{first} {second} The directory lists {quantity} school {"record" if len(schools)==1 else "records"} at {name} addresses.'


def local_page(writer, city, schools, colleges, state_label, editorial, nearby_schools, nearby_colleges, school_context):
    route = city_route(city)
    state_route = '/states/' + city['state_slug'] + '/'
    label = city_name(city)
    crumbs = [('/states/', 'States'), (state_route, state_label)]
    related = section('Explore ' + city['name'], links((route + slug + '/', title) for slug, title in SECTIONS.items()))
    place_source = safe_url(city.get('source_url'))
    geography = ''
    if place_source:
        land = city.get('land_sqmi')
        footprint = f"The Census Bureau records {land:,.2f} square miles of land for {city['census_name']}. " if land is not None else ''
        geography = section('Which place does this guide cover?',
                            '<p>' + escape(footprint) + 'For the official geographic boundary, see ' + link(place_source, city.get('census_name') or label)
                            + ' in the U.S. Census Bureau directory. A school mailing address can cover a different area from its attendance zone.</p>')
    elif city.get('postal'):
        geography = section('How to read these addresses',
                            '<p>' + escape(city['name']) + ' is the locality recorded in the school or college mailing address. Ask the district which campus serves your street.</p>')
    current_schools = [r for r in schools if not r.get('status_review')]
    current_colleges = [r for r in colleges if not r.get('status_review')]
    if schools and not current_schools:
        school_answer = f'The K–12 directory records for {label} have operating-status updates. Read each update before making enrollment plans.'
    else:
        school_answer = school_opening(city, current_schools, nearby_schools)
    college_note = editorial if editorial and editorial.get('topic') == 'college' else None
    school_note = editorial if not college_note else None
    additional_answers = school_note.get('additional_answers', []) if school_note else []
    writer.write(route+'k12/', f'K–12 schools in {label}', school_answer,
                 [*(local_note(answer) for answer in additional_answers), school_list(schools, school_context),
                  nearby_section(nearby_schools,'k12',city['name']), geography, related], crumbs,
                 bool(school_note or any(row.get('editorial') or row.get('status_review') for row in schools)),
                 lead_note=school_note)
    ipeds_url = 'https://nces.ed.gov/ipeds/datacenter/DataFiles.aspx?gotoReportId=7&year=2024'
    ipeds_source = link(ipeds_url, 'NCES IPEDS 2024–25 directory information (HD2024)')
    if current_colleges:
        campuses = sorted(current_colleges, key=lambda row: row['name'].casefold())
        first = campuses[0]
        control = first.get('control')
        level = first.get('level')
        street = first.get('street')
        college_answer = f"IPEDS lists {first['name']} at {fact_name(street)} in {label} for 2024–25." if street else f"IPEDS lists {first['name']} under {label} in its 2024–25 directory."
        if control and level:
            college_answer += f" IPEDS describes it as {control}, with an institutional level of {level}."
        if len(campuses) > 1:
            college_answer += f" The city has {len(campuses)} college listings, including {campuses[1]['name']}. Check the teaching location for your intended program before planning a visit."
        elif nearby_colleges:
            college_answer += f" If you can commute beyond {city['name']}, compare the listings in {nearby_colleges[0]['name']} too."
        evidence = f'These addresses come from the {ipeds_source}. Confirm where your intended program meets before planning a visit.'
        unitid = str(first.get('unitid') or '')
        if len(colleges) == 1 and re.fullmatch(r'[0-9]+', unitid):
            navigator = link('https://nces.ed.gov/collegenavigator/?id=' + unitid, first['name'] + ' in NCES College Navigator')
            evidence = f'For the institution record, see {navigator}. The address here comes from the {ipeds_source}. Confirm where your intended program meets before planning a visit.'
    elif colleges:
        college_answer = f'The federal directory lists institutions at {label} addresses with subsequent status updates. Their profiles explain the changes and link to official sources.'
        evidence = f'The historical addresses come from the {ipeds_source}. Follow the college profile links for verified operating-status updates.'
    else:
        college_answer = f'The federal college inventory has no address matched to {label}. Browse the {state_label} directory to find other locations.'
        evidence = f'The site matches institutions by their reported address in the {ipeds_source}. A college can teach classes at locations beyond its listed address.'
    college_source = section('Where do the college addresses come from?', '<p>' + evidence + '</p>')
    writer.write(route+'colleges/', f'Colleges in {label}', college_answer,
                 [*(local_note(answer) for answer in (college_note or {}).get('additional_answers', [])),
                  college_list(colleges), college_source, section('Explore statewide', links([(state_route+'college/', state_label+' colleges')])),
                  nearby_section(nearby_colleges,'colleges',city['name']), geography, related], crumbs,
                 bool(college_note), lead_note=college_note)
    category_links = links((route + 'services/' + slug + '/', name) for slug, (name, _) in CATEGORIES.items())
    service_example = support_copy('after-school-enrichment', city, current_schools, current_colleges, nearby_schools)
    writer.write(route+'services/', f'Student services in {label}',
                 f'Find questions to ask about tutoring, after-school care and student support in {city["name"]}.',
                 [section('Planning around the school day', '<p>' + escape(service_example) + '</p>'),
                  section('Choose the support you need',category_links), related], crumbs, False)
    for slug,(name,guide) in CATEGORIES.items():
        local_answer = support_copy(slug, city, current_schools, current_colleges, nearby_schools)
        writer.write(route+'services/'+slug+'/', name+' in '+label, local_answer,
                     [section('Before you call', '<p>' + escape(guide) + '</p>'),
                      section('Where to start',links([(route+'k12/','Find a school in '+city['name']),('/services/'+slug+'/',name+' guide')])),related],
                     [*crumbs,(route+'services/','Student services in '+city['name'])],False)



def school_finder(options):
    choices = ''.join(f'<option value="{code}">{escape(name)}</option>' for name,code in sorted(options))
    return f'''<aside class="k12-search-card" data-national-school-finder><h3>Find a K–12 school</h3>
<div class="school-search-grid"><label>State<select name="state"><option value="">Choose a state</option>{choices}</select></label>
<label>School, city, district or ZIP code<input type="search" name="query" placeholder="School name or locality"></label>
<label>School type<select name="sector"><option value="">All types</option><option>Public</option><option>Private</option><option>Charter</option></select></label></div>
<p role="status" aria-live="polite">Choose a state to search its school records.</p><ul></ul><button type="button" hidden>Show more schools</button>
<noscript>Browse the state directories below to find your school.</noscript></aside>
<script defer src="/assets/national-school-finder.js"></script>'''


def write_school_finder_data(output, places, grouped, unmatched):
    code = places[0]['state']
    state_slug = places[0]['state_slug']
    rows = []
    sources = [(city_route(city)+'k12/', grouped[city_route(city)]) for city in places]
    sources.append(('/states/'+state_slug+'/k12/', unmatched))
    for route, records in sources:
        for record in records:
            school_type = record['sector']
            rows.append({
                'name': record['name'], 'locality': record['city'], 'type': school_type,
                'district': record.get('district',''), 'county': record.get('county',''),
                'charter': bool(record.get('charter')), 'zip': record.get('zip',''),
                'grades': ' '.join(str(record.get(field) or '') for field in ('grade_low','grade_high')).strip(),
                **({'statusLabel':status_label(record['status_review'])} if record.get('status_review') else {}),
                'href': route+'#school-'+school_type.lower()+'-'+record['id']
            })
    rows.sort(key=lambda row:row['name'].casefold())
    directory = output / 'assets/data/k12-directory'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (code+'.json')).write_text(json.dumps(rows,ensure_ascii=False,separators=(',',':')),encoding='utf-8')


def college_state_boxes(html, colleges, profiles):
    """Build the summary cards from the records behind each state directory."""
    start = html.index('<div class="college-state-summary-grid">')
    end = html.index('<div class="college-discovery-strip">', start)
    descriptions = dict(re.findall(r'<h3>([^<]+)</h3><p>([^<]+)</p>', html[start:end]))
    groups = defaultdict(list)
    for row in colleges:
        groups[row['state']].append(row)
    options, cards = [], []
    for state, rows in sorted(groups.items()):
        slug, code = rows[0]['stateSlug'], rows[0]['stateCode']
        cities = Counter(r['city'] for r in rows if r['city'] and not r.get('status_review'))
        top = sorted(cities, key=lambda city: (-cities[city], city))[:3]
        names = [escape(city) for city in top]
        places = (', '.join(names[:-1]) + ', or ' + names[-1]) if len(names) > 2 else ' or '.join(names)
        summary = descriptions.get(state) or (
            f'Explore colleges by city in {escape(state)}. Start with {places}.' if places
            else f'Review campus locations and status updates in {escape(state)}.')
        guides = sum(r['unitid'] in profiles for r in rows)
        label = 'full guide' if guides == 1 else 'full guides'
        detail = f' · {guides:,} {label}' if guides else ''
        options.append(f'<option value="{escape(slug)}">{escape(state)}</option>')
        cards.append(
            f'<a class="college-state-summary-card" href="colleges/{escape(slug)}/">'
            f'<strong>{len(rows):,}</strong><span>college listings{detail}</span>'
            f'<h3>{escape(state)}</h3><p>{summary}</p><em>Browse {escape(code)} colleges →</em></a>')
    boxes = ('<div id="collegeStateBrowser"><label for="collegeStateJump">Go to a state</label> '
             '<select id="collegeStateJump"><option value="">Choose a state</option>'
             + ''.join(options) + '</select> <a href="#allCollegeGrid">Skip to college listings ↓</a>'
             '<div class="college-state-summary-grid">' + ''.join(cards) + '</div></div>')
    markup = html[:start] + boxes + html[end:]
    assets = ('<link rel="stylesheet" href="/assets/college-states.css">'
              '<script defer src="/assets/college-states.js"></script>')
    return markup.replace('</head>', assets + '</head>', 1)


def extend_college_search(html, colleges, profiles):
    html = college_state_boxes(html, colleges, profiles)
    html = html.replace('Start by state, then use search and tags to narrow the list. Each card now carries personality: campus lens, fit score, tags, and an Ask Rori action.',
                        'Choose a state to browse by city, or use the search above to find a college. Listings include campus status updates. Full guides cover academics, costs and student life.')
    html = remove_medaille_recruitment_card(html)
    for row in colleges:
        if row.get('status_review'):
            html = remove_recruitment_card(html, row['path'])
    grid = re.search(r'<div\b[^>]*\bid="allCollegeGrid"[^>]*>',html)
    if not grid:
        raise ValueError('Cannot locate the existing college search result grid')
    known = set(re.findall(r'<a\b[^>]*\bclass="[^"]*\ball-college-card\b[^"]*"[^>]*\bhref="([^"]+)"',html))
    cards = []
    for row in sorted(colleges,key=lambda r:r['name'].casefold()):
        path = row['path'].lstrip('/')
        if path in known:
            continue
        name,city,state = (escape(str(row.get(k) or '')) for k in ('name','city','state'))
        control,level = (escape(str(row.get(k) or '')) for k in ('control','level'))
        detail = escape(status_label(row['status_review'])) if row.get('status_review') else f'{control} · {level}'
        cards.append(f'<a class="all-college-card" href="{escape(path)}" data-state="{escape(row["stateSlug"])}" data-tags="{control}">'
                     f'<div class="all-college-body"><h3>{name}</h3><p>{city}, {state}</p><p>{detail}</p></div></a>')
    depth = 1
    for match in re.finditer(r'</?div\b[^>]*>',html[grid.end():],re.I):
        depth += -1 if match[0].startswith('</') else 1
        if depth == 0:
            at = grid.end()+match.start()
            html = html[:at]+''.join(cards)+html[at:]
            break
    else:
        raise ValueError('Invalid college result grid markup')
    total = len(known)+len(cards)
    html = html.replace('193 hubs shown',f'{total:,} hubs shown').replace('193 college hubs, rebuilt around fit.', 'Find a college by name, state or campus city.')
    html = html.replace('Three-state launch','College directory').replace('Search 193 college hubs across New York, New Jersey, and Florida with SIMC Fit Scores, campus vibe, Rori prompts, Professor Pulse, Campus Pulse, and shortlist support.', 'Search college campuses across the United States by name, state, city and school type.')
    html = html.replace('<strong>193</strong><span>College Hubs<br/>Across 3 States</span>', f'<strong>{total:,}</strong><span>College profiles</span>')
    return html


def guide_resources(site):
    """Add topic-specific verification steps to the legacy guide library."""
    sources = {"504":"https://www.ed.gov/laws-and-policy/civil-rights-laws/disability-discrimination/frequently-asked-questions-section-504-free-appropriate-public-education-fape","pub":"https://nces.ed.gov/ccd/schoolsearch/?lv=true","priv":"https://nces.ed.gov/surveys/pss/privateschoolsearch/index.asp","nav":"https://nces.ed.gov/collegenavigator/","ide":"https://sites.ed.gov/idea/regs/b/d/300.320/a","care":"https://www.childcare.gov/state-resources"}
    for page in (site / 'guides').glob('*.html'):
        html = page.read_text(encoding='utf-8')
        if '</article>' not in html or 'data-check-resources' in html:
            continue
        key = page.stem
        if 'bullying' in key:
            url, label, advice = 'https://www.stopbullying.gov/resources/get-help-now', 'StopBullying.gov', 'Use the situation-specific contacts to decide whom to reach. Keep dates and a copy of the response from the school.'
        elif 'iep-vs-504' in key:
            url, label, advice = sources['504'], 'Department of Education guidance on Section 504', 'Bring your questions to the school team. For the IEP side of the comparison, also read the federal definition linked below.'
        elif '504' in key:
            url, label, advice = sources['504'], 'Department of Education guidance on Section 504', 'Use the federal questions and answers to prepare for a conversation with the district coordinator.'
        elif re.search('iep|autism|special-education|learning-differences', key):
            url, label, advice = sources['ide'], 'Federal IEP definition', 'Look for the parts about goals and progress reports. Ask the school for an example of how it tracks progress in a classroom.'
        elif re.search('preschool|after-school-care', key):
            url, label, advice = sources['care'], 'ChildCare.gov state resources', 'Choose your state and look up the program. Check the site address and ages served before arranging a visit.'
        elif re.search('fafsa|scholarships|college-costs', key):
            url, label, advice = 'https://studentaid.gov/h/apply-for-aid/fafsa', 'Federal Student Aid FAFSA page', 'Confirm the application year and compare it with the dates in each college’s aid instructions.'
        elif re.search('major|trade-school|undecided', key):
            url, label, advice = 'https://www.bls.gov/ooh/', 'Occupational Outlook Handbook', 'Compare the entry requirements for two occupations you are considering. Ask a program adviser which classes prepare you for each path.'
        elif re.search('college|dual-enrollment|reach-target', key):
            url, label, advice = sources['nav'], 'NCES College Navigator', 'Look up the exact campus and check its programs, enrollment and cost data. Compare the reporting year with the year you plan to attend.'
        elif re.search('private|montessori', key):
            url, label, advice = sources['priv'], 'NCES private school search', 'Match the school name and town before comparing grades. Contact the campus directly for current tuition and places available.'
        else:
            url, label, advice = sources['pub'], 'NCES public school search', 'Check the campus address and district before calling. The directory identifies the school. Ask the district to confirm current programs and eligibility at your address.'
        links_html = link(url, label)
        if 'iep-vs-504' in key:
            links_html += ' · ' + link(sources['ide'], 'Federal IEP definition')
        block = '<section data-check-resources><h2>Where to verify details</h2><p>'+escape(advice)+'</p><p>'+links_html+'</p></section>'
        page.write_text(html.replace('</article>', block+'</article>', 1), encoding='utf-8')


def render(args):
    writer = Directory(args.root, args.output)
    cities, schools, colleges = (read_json(path) for path in (args.cities, args.schools, args.colleges))
    attach_school_notes(schools, args.root / 'content/school-local.json')
    attach_status_reviews(schools, args.root / 'content/school-status-review.json',
                          lambda r: f'{r["sector"].lower()}-{r["id"]}')
    notes = read_json(args.root / 'content/state-local.json')
    states, grouped, unmatched = make_localities(cities, schools, colleges)
    city_notes = load_city_notes(args.root / 'content', states)
    state_links = []
    comparison_counts = Counter()
    for code, places in sorted(states.items()):
        state_slug = places[0]['state_slug']
        name = state_name(state_slug)
        route = '/states/' + state_slug + '/'
        state_links.append((route, name))
        places.sort(key=lambda p: (p['name'].casefold(), p['slug']))
        school_pages = [(city_route(city)+'k12/', grouped['schools'].get(city_route(city),[])) for city in places]
        school_pages.append((route+'k12/', unmatched['schools'][code]))
        school_urls = {(r['sector'],r['id']): page+'#school-'+r['sector'].lower()+'-'+r['id']
                       for page,records in school_pages for r in records}
        state_context, state_counts = build_school_context(
            (r for _,records in school_pages for r in records if not r.get('status_review')),school_urls)
        comparison_counts.update(state_counts)
        crumbs = [('/states/', 'States')]
        note = local_note(notes.get(state_slug))
        state_colleges = [row for row in colleges if row['stateCode'] == code]
        city_sections = {}
        for topic in SECTIONS:
            city_sections[topic] = city_directory(places, topic)
        topic_links = section('Find your directory', links((route + topic + '/', title)
                              for topic,title in [('k12','K–12 schools'),('college','Colleges'),('services','Student services')]))
        largest = sorted((p for p in places if grouped['schools'].get(city_route(p))),
                         key=lambda p: (-len(grouped['schools'][city_route(p)]), p['name']))[:2]
        examples = ' and '.join(p['name'] for p in largest)
        school_total = sum(len(records) for _,records in school_pages)
        writer.write(route, name+' schools, colleges and student services',
                     f'{examples} have the largest groups of K–12 listings by mailing locality in {name}. Browse {len(places):,} communities or choose a statewide directory below.',
                     [note, topic_links, city_sections['k12']], crumbs)
        for topic,title in [('k12','K–12 schools'),('college','Colleges'),('services','Student services')]:
            city_topic = 'colleges' if topic == 'college' else topic
            extra = ''
            if topic == 'college':
                extra = section('State college directory',links([('/colleges/'+state_slug+'/',name+' college profiles')])) + college_list(state_colleges)
            elif topic == 'k12':
                extra = school_list(unmatched['schools'][code],state_context)
            elif (args.root / 'services' / state_slug / 'index.html').is_file():
                legacy_services = '/services/' + state_slug + '/'
                extra = section('State service resources', links([(legacy_services, name + ' student service resources')]))
            heading = title + ' in ' + name
            if topic == 'college':
                heading = name + ' college search by city'
                locations = Counter(r['city'] for r in state_colleges if r.get('city'))
                common = ' and '.join(city for city, _ in locations.most_common(2))
                summary = (f'{common} are among the most frequent mailing cities in the {name} college directory. '
                           f'Browse {len(state_colleges):,} institutions by campus name or select a city to compare local options.')
                extra += section('About the college listings', '<p>Check institution details in ' +
                                 link('https://nces.ed.gov/collegenavigator/', 'NCES College Navigator') + ' before visiting.</p>')
            elif topic == 'k12':
                summary = (f'The {name} directory includes {school_total:,} public and private school records. '
                           f'Compare listings in {examples} or choose another mailing locality. Confirm attendance boundaries with the district.')
            else:
                summary = (f'In {name}, choose the student’s locality first. The directory covers {examples} and other communities. '
                           'Compare tutoring, disability support and after-school options against the student’s schedule.')
                if not extra:
                    extra = section('Service directory', links([('/services/'+state_slug+'/',name+' student service directory')]))
            writer.write(route + topic + '/', heading, summary,
                         [note if topic == 'k12' else '', extra, city_sections[city_topic]], [*crumbs, (route, name)])
        writer.write('/services/'+state_slug+'/', name+' student service directory',
                     f'Choose a {name} community to find resources for your student.',
                     [city_sections['services']], crumbs, False)
        write_school_finder_data(args.output, places, grouped['schools'], unmatched['schools'][code])
        nearby_schools = nearby_options(places, grouped['schools'])
        nearby_colleges = nearby_options(places, grouped['colleges'])
        for city in places:
            local_page(writer, city, grouped['schools'][city_route(city)], grouped['colleges'][city_route(city)], name,
                       city_notes.get(state_slug+'/'+city['slug']), nearby_schools.get(city['slug'], []),
                       nearby_colleges.get(city['slug'], []),state_context)
        verify_status_updates(args.output, school_pages, state_colleges)
    writer.write('/states/', 'Explore schools by state',
                 'Choose a state to find local K–12 schools, colleges and student services.',
                 [section('State education hubs',links(sorted(state_links,key=lambda item:item[1])))],
                 [('/','Home')], preserve=False)
    for filename,topic,title in [('k12.html','k12','K–12 schools'),('college.html','college','Colleges'),('services.html','services','Student services')]:
        source = args.root / filename
        html = source.read_text()
        if filename == 'college.html':
            html = extend_college_search(html, colleges, load_profiles(args.root, colleges))
        if filename == 'k12.html':
            options = [(state_name(places[0]['state_slug']), code) for code,places in states.items()]
            html, count = re.subn(r'<aside class="k12-search-card" data-school-directory=""[^>]*>.*?</aside>',
                                  lambda _:school_finder(options), html, flags=re.S)
            if count != 1:
                raise ValueError('Expected the existing K–12 landing page search card')
            html = html.replace('school decisions work differently in New York, New Jersey, and Florida.',
                                'school enrollment and available programs vary by community.')
            asset = args.output / 'assets/national-school-finder.js'
            asset.write_bytes(Path(__file__).with_name('render_school_finder.js').read_bytes())
        # A previously staged site may already contain this navigation.
        html = re.sub(r'<!-- nationwide-directory -->.*?<!-- /nationwide-directory -->', '', html, flags=re.S)
        block = section(title + ' by state', links((url+topic+'/', state)
                        for url,state in sorted(state_links, key=lambda item:item[1])))
        addition = '<!-- nationwide-directory -->' + block + '<!-- /nationwide-directory -->'
        (args.output / filename).write_text(append_to_main(html, addition), encoding='utf-8')
    guide_resources(args.output)
    writer.finish_sitemap(colleges)
    print(f"NCES record comparisons: {sum(comparison_counts.values()):,} schools ({dict(comparison_counts)}).")
    print(f'Rendered {writer.count:,} directory pages for {len(states)} states.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('root','output','cities','schools','colleges'):
        parser.add_argument('--'+flag, required=True, type=Path)
    render(parser.parse_args())
