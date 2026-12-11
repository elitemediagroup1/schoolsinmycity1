"""Publish permission-cleared School Commons activities, or build a separate local preview.

Public mode: python scripts/school_commons.py --site SITE --registry content/school-commons.json
Preview: add --drafts PRIVATE_INPUT.json --preview-output PRIVATE_DIRECTORY.
A preview never modifies SITE. Draft inputs and previews must be outside the repository and SITE.

Both input files contain an activities array. An activity requires slug, title, answer,
creator, source_url, materials (strings) and steps (strings). Public entries require
status="approved" and rights={"use":"activity-text","status":"approved","reference":"..."}.
References are public-safe permission identifiers. Optional intro is a creator-supplied
tip, related lists relevant approved activity slugs, and related_routes lists editorial
placements as root-relative site URLs. Optional media items have type=image or video,
url, credit, alt (image) or transcript (video), and their own rights for website-image or
website-video. Video must specify scope="full" or "clip" matching rights.scope and
rights.presentation="inline-playback". A separate transcript_rights grant for website-transcript
must match that scope. Spoken videos require captions_url plus a matching captions_rights
grant for website-captions; explicitly silent videos may set silent=true. Unlicensed media
and transcripts are omitted even in previews. An explicitly related draft can appear as a
companion link only when both records are rendered in the separate private preview.
"""
import argparse
from collections import defaultdict
from html import escape
import json
from pathlib import Path, PurePosixPath
import re
import shutil
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

BASE = "https://schoolsinmycity.com"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ROOT = "school-commons/"
INTRO = "Projects and ideas from teachers and creators to try at home or in the classroom."
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
NAV_PAGES = ("index.html", "guides.html", "k12.html", "college.html", "services.html", "states/index.html")
START, END = "<!-- school-commons-nav -->", "<!-- /school-commons-nav -->"
FSTART, FEND = "<!-- school-commons-footer -->", "<!-- /school-commons-footer -->"
RSTART, REND = "<!-- school-commons-related -->", "<!-- /school-commons-related -->"
MARKER = "<!-- school-commons-generated -->"


def https(value):
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError(f"Expected an HTTPS URL: {value!r}")
    return value


def required(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing {field!r} in {record.get('slug', 'activity')}")
    return value.strip()


def cleared(record, use):
    rights = record.get("rights") or {}
    return (isinstance(rights, dict) and rights.get("status") == "approved"
            and rights.get("use") == use and bool(str(rights.get("reference") or "").strip()))


def load_records(path, public):
    activities = json.loads(path.read_text(encoding="utf-8"))["activities"]
    if not isinstance(activities, list):
        raise ValueError("activities must be a list")
    result = {}
    for row in activities:
        slug = required(row, "slug")
        if not SLUG.fullmatch(slug) or slug in result:
            raise ValueError(f"Invalid or duplicate activity slug: {slug}")
        if public and (row.get("status") != "approved" or not cleared(row, "activity-text")):
            raise ValueError(f"Public registry contains an uncleared activity: {slug}")
        for field in ("title", "answer", "creator", "source_url"):
            required(row, field)
        https(row["source_url"])
        for field in ("materials", "steps"):
            items = row.get(field)
            if not isinstance(items, list) or not items or any(not isinstance(i, str) or not i.strip() for i in items):
                raise ValueError(f"{slug} needs explicit {field}")
        result[slug] = row
    return result


def anchor(url, label):
    return '<a href="' + escape(url, quote=True) + '">' + escape(label) + '</a>'


def block(title, body):
    return '<section class="wrap"><h2>' + escape(title) + '</h2>' + body + '</section>'


def items(tag, values):
    return '<' + tag + '>' + ''.join('<li>' + value + '</li>' for value in values) + '</' + tag + '>'


def media_item(item):
    kind = item.get("type")
    if kind not in {"image", "video"} or not cleared(item, "website-" + kind):
        return ""
    if kind == "video":
        scope = item.get("scope")
        if (scope not in ("full", "clip") or item["rights"].get("scope") != scope
                or item["rights"].get("presentation") != "inline-playback"):
            return ""
        for grant, use in [("transcript_rights", "website-transcript"),
                           ("captions_rights", "website-captions")]:
            if grant == "captions_rights" and item.get("silent") is True:
                continue
            permission = item.get(grant) or {}
            if not cleared({"rights": permission}, use) or permission.get("scope") != scope:
                return ""
    src = escape(https(required(item, "url")), quote=True)
    credit = escape(required(item, "credit"))
    if kind == "image":
        body = '<img loading="lazy" src="' + src + '" alt="' + escape(required(item, "alt"), quote=True) + '">'
    else:
        track = ""
        if item.get("silent") is not True:
            captions = escape(https(required(item, "captions_url")), quote=True)
            track = '<track kind="captions" srclang="en" label="English" src="' + captions + '" default>'
        body = '<video controls playsinline crossorigin="anonymous" preload="metadata" src="' + src + '">' + track + '</video>'
        body += '<details><summary>Video transcript</summary><p>' + escape(required(item, "transcript")) + '</p></details>'
    return '<figure>' + body + '<figcaption>' + credit + '</figcaption></figure>'


def article(row, records, preview):
    href = (lambda slug: "../" + slug + "/index.html") if preview else (lambda slug: "/" + ROOT + slug + "/")
    source = anchor(row["source_url"], "Original post by " + row["creator"])
    parts = ['<p class="advisor-lede">' + escape(row["answer"]) + '</p>',
             '<p>Activity by <strong>' + escape(row["creator"]) + '</strong>. ' + source + '.</p>']
    if row.get("intro"):
        parts.append('<p>' + escape(row["intro"]) + '</p>')
    parts.extend([block("Materials", items("ul", map(escape, row["materials"]))),
                  block("Steps", items("ol", map(escape, row["steps"])))])
    parts.extend(media_item(item) for item in row.get("media", []))
    related = []
    for slug in dict.fromkeys(row.get("related", [])):
        if slug != row["slug"] and slug in records and (
                preview or (records[slug].get("status") == "approved" and cleared(records[slug], "activity-text"))):
            related.append(anchor(href(slug), records[slug]["title"]))
    if related:
        parts.append(block("Related activities", items("ul", related)))
    return ''.join(parts)


def layout(title, description, body, slug, preview):
    depth = "../" if slug else ""
    home = depth + "index.html" if preview else "/" + ROOT
    canon = BASE + "/" + ROOT + (slug + "/" if slug else "")
    discovery = ('<meta name="robots" content="noindex,nofollow,noarchive">' if preview else
                 '<link rel="canonical" href="' + canon + '"><meta property="og:url" content="' + canon + '">')
    if preview:
        css = '<link rel="stylesheet" href="' + depth + 'styles.css">'
        nav = '<header><div class="wrap nav">' + anchor(home, "School Commons") + '</div></header>'
        footer = ''
    else:
        css = '<link rel="stylesheet" href="/assets/styles.css">'
        nav = ('<header><div class="wrap nav"><a class="brand" href="/"><img src="/assets/schools-logo-transparent.png" alt="Schools In My City"></a>'
               '<button class="menu-btn" aria-controls="site-nav" aria-expanded="false" onclick="this.setAttribute(\'aria-expanded\', document.body.classList.toggle(\'nav-open\'))">Menu</button>'
               '<nav id="site-nav" aria-label="Main navigation">' + ''.join(anchor(link, name) for link, name in
               [("/k12.html","K–12"),("/college.html","College"),("/services.html","Services"),("/states/","States"),("/guides.html","Guides"),(home,"School Commons"),("/blueprint.html","My Student Blueprint")]) + '</nav></div></header>')
        footer = '<footer><div class="wrap">' + anchor("/editorial-standards.html","Editorial standards") + ' · ' + anchor("/contact.html","Contact") + '</div></footer>'
    breadcrumb = '<nav aria-label="Breadcrumb">' + anchor(home, "The School Commons") + '</nav>' if slug else ''
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + escape(title) + ' | Schools In My City</title><meta name="description" content="' + escape(description, quote=True) + '">'
            + discovery + css + '<style>.commons{max-width:68ch;margin-inline:auto;padding:clamp(1rem,4vw,3rem);overflow-wrap:anywhere}.commons nav[aria-label="Breadcrumb"]{display:block;position:static;background:transparent;border:0;border-radius:0;box-shadow:none;padding:0}.commons section{padding:1rem 0}.commons figure{margin:1rem 0}.commons img,.commons video{max-width:100%;height:auto}.commons li{margin:.5em 0}.skip{position:absolute;left:-999em}.skip:focus{left:1rem;z-index:10;background:white}</style>'
            '</head><body>' + MARKER + '<a class="skip" href="#content">Skip to activity content</a>' + nav
            + '<main id="content" class="wrap commons">' + breadcrumb + '<h1>' + escape(title) + '</h1>' + body + '</main>' + footer + '</body></html>')


def render_pages(folder, records, preview):
    folder.mkdir(parents=True, exist_ok=True)
    links = []
    for slug, row in records.items():
        href = slug + '/index.html' if preview else '/' + ROOT + slug + '/'
        links.append(anchor(href, row["title"]) + ' by ' + escape(row["creator"]))
        target = folder / slug / "index.html"
        target.parent.mkdir(exist_ok=True)
        target.write_text(layout(row["title"], row["answer"], article(row, records, preview), slug, preview), encoding="utf-8")
    body = '<p>' + escape(INTRO) + '</p>' + items("ul", links)
    (folder / "index.html").write_text(layout("The School Commons", INTRO, body, "", preview), encoding="utf-8")


def path_for(route):
    url = urlsplit(route)
    if (url.scheme or url.netloc or url.query or url.fragment or not route.startswith("/") or "//" in route
            or not re.fullmatch(r"/[a-z0-9./_-]*", route) or ".." in PurePosixPath(route).parts):
        raise ValueError(f"Unsupported editorial placement: {route}")
    result = route.lstrip("/") + ("index.html" if route.endswith("/") else "")
    if not result.endswith(".html"):
        raise ValueError(f"Editorial placement must point to a page: {route}")
    return result


def synchronize_links(site, placements, previous, enabled):
    nav_paths = set(NAV_PAGES)
    guide_folder = site / "guides"
    if guide_folder.is_dir():
        nav_paths.update(page.relative_to(site).as_posix() for page in guide_folder.rglob("*.html"))
    for path in nav_paths | set(placements) | set(previous):
        file = site / path
        if not file.is_file():
            if path in placements:
                raise ValueError(f"Missing related activity placement: {path}")
            continue
        original = file.read_text(encoding="utf-8")
        src = original
        for begin, end in [(START, END), (FSTART, FEND), (RSTART, REND)]:
            src = re.sub(re.escape(begin) + r".*?" + re.escape(end), "", src, flags=re.S)
        if enabled and path in nav_paths:
            match = re.search(r'<header\b.*?<nav\b[^>]*>.*?(</nav>)', src, re.S | re.I)
            if not match:
                raise ValueError(f"Missing header nav in {path}")
            idx = match.start(1)
            src = src[:idx] + START + anchor("/" + ROOT, "School Commons") + END + src[idx:]
            explore = re.search(r'<footer\b.*?<strong>Explore</strong>\s*<p\b[^>]*>.*?(</p>)', src, re.S | re.I)
            if explore:
                idx = explore.start(1)
                src = src[:idx] + FSTART + " • " + anchor("/" + ROOT, "School Commons") + FEND + src[idx:]
        if placements.get(path):
            idx = src.lower().rfind("</main>")
            if idx < 0:
                idx = src.lower().find("<footer")
            if idx < 0:
                raise ValueError(f"Missing page content in {path}")
            src = src[:idx] + RSTART + block("School Commons activities", items("ul", placements[path])) + REND + src[idx:]
        if src != original:
            file.write_text(src, encoding="utf-8")


def synchronize_sitemap(site, records):
    path = site / "sitemap.xml"
    sitemap = ET.parse(path)
    root = sitemap.getroot()
    ET.register_namespace("", NS)
    def add(parent, tag, url):
        ET.SubElement(ET.SubElement(parent, "{"+NS+"}"+tag), "{"+NS+"}loc").text = url
    separate = root.tag == "{"+NS+"}sitemapindex"
    if not separate and root.tag != "{"+NS+"}urlset":
        raise ValueError("Invalid site sitemap")
    supplement = site / "sitemap-school-commons.xml"
    for node in list(root):
        url = node.findtext("{"+NS+"}loc", "")
        if url.startswith(BASE + "/" + ROOT) or url == BASE + "/" + supplement.name:
            root.remove(node)
    if supplement.exists():
        supplement.unlink()
    if records:
        target = ET.Element("{"+NS+"}urlset") if separate else root
        add(target, "url", BASE + "/" + ROOT)
        for slug in records:
            add(target, "url", BASE + "/" + ROOT + slug + "/")
        if len(target) > 50000:
            raise ValueError("Commons URLs overflow this sitemap; split the site sitemap first")
        if separate:
            ET.ElementTree(target).write(supplement, encoding="utf-8", xml_declaration=True)
            add(root, "sitemap", BASE + "/" + supplement.name)
    sitemap.write(path, encoding="utf-8", xml_declaration=True)


def publish(site, records):
    folder = site / ROOT
    manifest = folder / "placements.json"
    if folder.exists() and not manifest.is_file():
        raise ValueError(f"Refusing to replace an unmanaged directory: {folder}")
    if not records and not manifest.exists():
        return
    if manifest.is_file():
        # An editor may have added a hand-authored file to an old output folder.
        for entry in folder.rglob("*"):
            if entry == manifest or entry.is_dir():
                continue
            if (entry.name != "index.html" or entry.is_symlink()
                    or MARKER not in entry.read_text(encoding="utf-8")):
                raise ValueError(f"Unmanaged file in generated School Commons directory: {entry}")
    previous = [path_for("/"+p) for p in json.loads(manifest.read_text())] if manifest.exists() else []
    placements = defaultdict(list)
    for slug, row in records.items():
        for route in dict.fromkeys(row.get("related_routes", [])):
            path = path_for(route)
            if not (site / path).is_file():
                raise ValueError(f"Unknown activity placement: {route}")
            placements[path].append(anchor("/"+ROOT+slug+"/", row["title"]))
        article(row, records, False)
    synchronize_links(site, placements, previous, bool(records))
    synchronize_sitemap(site, records)
    if manifest.exists():
        shutil.rmtree(folder)
    if records:
        render_pages(folder, records, False)
        manifest.write_text(json.dumps(sorted(placements)), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("site", "registry", "drafts", "preview-output"):
        parser.add_argument("--"+field, type=Path, required=field in ("site","registry"))
    args = parser.parse_args()
    records = load_records(args.registry, True)
    if bool(args.drafts) != bool(args.preview_output):
        parser.error("Supply both --drafts and --preview-output for editorial previews")
    if args.preview_output:
        for path in [args.drafts.resolve(), args.preview_output.resolve()]:
            if any(path.is_relative_to(root.resolve()) for root in (args.registry.parent.parent, args.site)):
                parser.error("Drafts and previews must be outside the public site and source repository")
        if args.preview_output.exists() and any(args.preview_output.iterdir()):
            parser.error("Choose an empty preview directory to avoid retaining older draft pages")
        drafts = load_records(args.drafts, False)
        if records.keys() & drafts.keys():
            raise ValueError("Draft slugs conflict with published activities")
        render_pages(args.preview_output, {**records, **drafts}, True)
        css = args.site / "assets/styles.css"
        if css.is_file():
            shutil.copyfile(css, args.preview_output / "styles.css")
        else:
            (args.preview_output / "styles.css").write_text("body{font:1rem/1.55 system-ui,sans-serif}", encoding="utf-8")
        print(f"Rendered {len(drafts)} private drafts and {len(records)} approved activities for review.")
    else:
        publish(args.site, records)
        print(f"School Commons: {len(records)} approved public activities.")


if __name__ == "__main__":
    main()
