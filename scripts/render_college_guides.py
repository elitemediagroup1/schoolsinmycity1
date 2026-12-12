"""Reviewed, multi-source college guides. Short campus Q&As remain independent."""
from datetime import date
import hashlib
from html import escape as esc
import json
import re
from urllib.parse import urlsplit

TOPICS = {
    'path': ('academics', 'Academic paths'),
    'admission': ('admissions', 'Admissions and transfer'),
    'cost': ('cost', 'Cost and aid'),
    'daily': ('experience', 'Getting around'),
    'support': ('support', 'Student life and support'),
    'career': ('careers', 'Career preparation'),
    'visit': ('compare', 'Questions for a visit'),
}
REGISTRY = 'content/college-profiles-local.json'


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate key in college profile registry')
    return obj


def load_profiles(root, records):
    profiles = json.loads((root / REGISTRY).read_text(encoding='utf8'), object_pairs_hook=unique_keys)
    return validate_profiles(profiles, records)


def validate_profiles(profiles, records):
    """Check both guide formats and prepare the original guides for rendering."""
    inventory = {r['unitid']: r for r in records}
    seen = set()
    for uid, p in profiles.items():
        row = inventory[uid]
        if (p['route'] != '/' + row['path'].removesuffix('index.html') or row.get('status_review')
                or p['name'] != row['name'] or p['status'] != 'complete' or date.fromisoformat(p['checked']) > date.today()):
            raise ValueError(f'Check campus identity, status or date for {uid}')
        if isinstance(p['sections'], list):
            # Retain previously reviewed long-form guides with a separate opening Q&A.
            p['sources'] = [(item['source_label'], item['source_url']) for item in p['sections']]
            if len(p['sections']) < 4 or len(set(p['sources'])) < 3:
                raise ValueError(f'Check existing college guide for {uid}')
            for item in p['sections']:
                parts = urlsplit(item['source_url'])
                if (not item['heading'].strip() or not item['text'].strip() or parts.scheme != 'https'
                        or not parts.hostname or parts.username is not None):
                    raise ValueError(f'Invalid original profile section for {uid}')
            continue
        sources = p['sources']
        if len({url for _, url in sources}) < 3 or set(p['sections']) != set(TOPICS):
            raise ValueError(f'Incomplete profile for {uid}')
        for label, url in sources:
            parts = urlsplit(url)
            if not label.strip() or parts.scheme != 'https' or not parts.hostname or parts.username is not None:
                raise ValueError(f'Invalid citation for {uid}')
        cited = set()
        words = 0
        for title, text, refs in p['sections'].values():
            if not (title.strip() and text.strip() and refs) or any(
                    type(i) is not int or not 0 <= i < len(sources) for i in refs):
                raise ValueError(f'Incomplete section for {uid}')
            key = ' '.join(text.casefold().split())
            if key in seen:
                raise ValueError(f'Duplicate profile section for {uid}')
            seen.add(key)
            words += len(text.split())
            cited.update(refs)
        if (words < 250 or cited != set(range(len(sources))) or not p['question'].endswith('?')
                or not p['answer'].strip()):
            raise ValueError(f'Check depth, answer and citation coverage for {uid}')
    return profiles


def guide_html(uid, p):
    links, sections = [], []
    for key, (anchor, label) in TOPICS.items():
        title, body, refs = p['sections'][key]
        links.append(f'<a href="#{anchor}">{label}</a>')
        sources = [p['sources'][i] for i in refs]
        citations = ' · '.join(f'<a href="{esc(url)}">{esc(name)}</a>' for name, url in sources)
        sections.append(f'<article class="card" id="{anchor}"><span class="pill">{label}</span>'
                        f'<h3>{esc(title)}</h3><p>{esc(body)}</p><p class="guide-links">{citations}</p></article>')
    checked = date.fromisoformat(p['checked'])
    intro = ('<h2>Plan your college visit</h2>' if p.get('template_sha256') else
             f'<h2>{esc(p["question"])}</h2><p>{esc(p["answer"])}</p>')
    return (f'<section id="school-story" class="wrap campus-guide" data-unitid="{uid}">'
            f'<div id="advisor-read">{intro}'
            f'<p class="guide-links">Sources checked <time datetime="{checked}">{checked:%B %d, %Y}</time></p></div>'
            f'<nav aria-label="In this college guide">{"".join(links)}</nav>'
            f'<div class="guide-grid">{"".join(sections)}</div></section>')


def render_guide(output, row, profile, original, *, namesake=False):
    uid = row['unitid']
    guide = guide_html(uid, profile)
    if profile.get('template_sha256'):
        # Only replace a reviewed snapshot of the generic template. Stop for any new hand edits.
        if hashlib.sha256(original.read_bytes()).hexdigest() != profile['template_sha256']:
            raise ValueError(f'Legacy profile changed, review edits before rebuilding {uid}')
        if 'This is the readable profile layer' not in output:
            raise ValueError(f'Unexpected legacy content at {uid}')
        start = output.index('<p class="advisor-lede">')
        lede = output[start:output.index('</p>', start)+4]
        if 'This hub looks at' not in lede:
            # Retain the original campus-specific introduction below the direct answer.
            guide = guide.replace('<div id="advisor-read">', '<div id="advisor-read">' + lede.replace(' class="advisor-lede"', ''), 1)
        actions = output[output.index('<div class="school-actions">', start):output.index('<div class="fit-score-panel">')]
        end = output.index('<section class="cream" id="ask-rori">')
        pulse = re.search(r'<section id="pulse">.*?</section>', output[start:end], re.S)
        # Retain verified media when present. Never imply a stock image depicts the campus.
        media = pulse[0] if pulse and re.search(r'data-youtube-channel-id="[^"]+"', pulse[0]) else ''
        hero = (f'<h2 class="advisor-lede">{esc(profile["question"])}</h2>{actions}</div>'
                '<div class="campus-intro"><span class="pill">College guide</span>'
                f'<p>{esc(profile["answer"])}</p><a class="btn" href="#school-story">Explore the guide</a></div>'
                '</div></section>')
        output = output[:start] + hero + guide + media + output[end:]
        output = output.replace('after the professor, pulse, cost, and fit questions.', 'after reviewing the costs and academic path.')
        output = output.replace('school-hub-grid"', 'school-hub-grid guide-hero"', 1)
    elif '<main class="campus-profile">' in output:
        # Keep the full-width identity panel intact and place the answer before the facts.
        output = output.replace('</section>', '</section>' + guide, 1)
    else:
        # Put the guide ahead of the federal data. Keep the original profile and controls.
        guide += ('<div class="row-actions"><a class="btn" href="/blueprint.html">Build My Shortlist</a>'
                  '<a class="btn alt" href="/rori.html">Ask Rori</a></div>')
        output = re.sub(r'</h1>', lambda _: '</h1>' + guide, output, count=1)
    name = re.search(r'<h1[^>]*>(.*?)</h1>', output, re.S)[1]
    # Identical school and city names can occur in different states.
    # Qualify metadata only, preserving the authored heading and canonical.
    if namesake:
        name += ' in ' + esc(row['city'] + ', ' + row['stateCode'])
    title = name + ' | Admissions, costs and campus life | Schools In My City'
    description = esc(profile['description'])
    output = re.sub(r'<title>.*?</title>', lambda _: '<title>'+title+'</title>', output, count=1)
    for field, value in [('name="description"', description), ('property="og:description"', description),
                         ('property="og:title"', title)]:
        output = re.sub(r'<meta\b(?=[^>]*'+field+r')[^>]*>',
                        lambda _: f'<meta {field} content="{value}">', output, count=1)
    return output.replace('</head>', '<link rel="stylesheet" href="/assets/college-guide.css"></head>', 1)


def verify_guide(markup, uid, profile):
    if "visit_address" in profile:
        address = profile["visit_address"]
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', markup, re.S)
        campus = [obj for obj in map(json.loads, blocks)
                  if isinstance(obj, dict) and obj.get("@type") == "CollegeOrUniversity"]
        values = {"streetAddress": address["street"], "addressLocality": address["city"],
                  "postalCode": address["zip"]}
        facts = re.search(r'<section [^>]*id="campus-facts"[^>]*>(.*?)</section>', markup, re.S)
        if (len(campus) != 1 or not facts or
                any(campus[0].get("address", {}).get(key) != value or esc(value) not in facts[1]
                    for key, value in values.items()) or
                f'href="{esc(address["source"])}"' not in facts[1]):
            raise ValueError(f'Campus visit address, citation or schema mismatch for {uid}')
    # Require visible sections, in-page navigation and the actual source hrefs in final output.
    if isinstance(profile['sections'], list):
        required = ['/blueprint.html', '/rori.html', 'href="https://schoolsinmycity.com'+profile['route']+'"']
        for item in profile['sections']:
            required.extend([esc(item['heading']), esc(item['text']), esc(item['source_url'])])
        if any(item not in markup for item in required):
            raise ValueError(f'Original guide missing from {uid}')
        return
    required = [f'data-unitid="{uid}"', esc(profile['question']), esc(profile['answer']),
                'href="https://schoolsinmycity.com'+profile['route']+'"']
    for key, (anchor, _) in TOPICS.items():
        title, text, _ = profile['sections'][key]
        required += [f'href="#{anchor}"', f'id="{anchor}"', esc(title), esc(text)]
    required += [f'href="{esc(url)}"' for _, url in profile['sources']]
    if profile.get('template_sha256'):
        required += ['blueprint.html', 'href="#ask-rori"', 'id="ask-rori"', 'saveCollege(']
    else:
        required += ['href="/blueprint.html"', 'href="/rori.html"']
    if any(item not in markup for item in required) or 'SIMC Fit Score' in markup:
        raise ValueError(f'Rendered college guide failed review for {uid}')
