"""Publish permission-cleared School Commons activities, or build a separate local preview.

Public mode: python scripts/school_commons.py --site SITE --registry content/school-commons.json
Preview: add --drafts PRIVATE_INPUT.json --preview-output PRIVATE_DIRECTORY.
A preview never modifies SITE. Draft inputs and previews must be outside the repository and SITE.

Both input files contain an activities array. An activity requires slug, title, answer,
creator and source_url. Hands-on entries require materials and steps as string lists.
Observations use kind="observation" and may supply a takeaways string list. Public entries require
status="approved" and rights={"use":"activity-text","status":"approved","reference":"..."}.
References are public-safe permission identifiers. Optional intro is a creator-supplied
tip, related lists relevant approved activity slugs, and related_routes lists editorial
placements as root-relative site URLs. Optional media items have type=image or video,
url, credit, alt (image) or transcript (video), and their own rights for website-image or
website-video. Video must specify scope="full" or "clip" matching rights.scope and
rights.presentation="inline-playback". A separate transcript_rights grant for website-transcript
must match that scope. Spoken videos require captions_url plus a matching captions_rights
grant for website-captions; explicitly silent videos may set silent=true. Unlicensed media
and transcripts are omitted even in previews. A type="embed" entry requires provider (youtube or tiktok),
asset_id, url (the original post), title, credit, and asset-specific website-embed rights
with the matching provider and asset_id. Native players are lazy-loaded with autoplay off.
Set illustration to an original artwork filename stem from assets/commons. An explicitly related draft can appear as a
companion link only when both records are rendered in the separate private preview. Optional featured=true
selects the approved player to feature on the public landing page.
"""
import argparse
from collections import defaultdict
from html import escape
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

BASE = "https://schoolsinmycity.com"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
ROOT = "school-commons/"
INTRO = "Projects and ideas from teachers and creators to try at home or in the classroom."
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
NAV_PAGES = ("blueprint.html", "index.html", "guides.html", "k12.html", "college.html", "services.html", "states/index.html")
START, END = "<!-- school-commons-nav -->", "<!-- /school-commons-nav -->"
FSTART, FEND = "<!-- school-commons-footer -->", "<!-- /school-commons-footer -->"
RSTART, REND = "<!-- school-commons-related -->", "<!-- /school-commons-related -->"
MARKER = "<!-- school-commons-generated -->"
ART_DIR = Path(__file__).resolve().parent.parent / "assets" / "commons"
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
        kind = row.get("kind","activity")
        if kind not in ("activity","observation"):
            raise ValueError(f"Unknown project format: {kind}")
        fields = ["materials","steps"] if kind == "activity" else [k for k in ("materials","steps") if row.get(k)]
        if row.get("takeaways"):
            fields.append("takeaways")
        for field in fields:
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


def provider_embed(item):
    if not cleared(item, "website-embed"):
        return ""
    provider, asset = item.get("provider"), item.get("asset_id")
    rights = item["rights"]
    if not isinstance(asset,str) or rights.get("provider") != provider or rights.get("asset_id") != asset:
        return ""
    source = urlsplit(https(required(item, "url")))
    if source.port is not None or source.fragment:
        return ""
    if provider == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]{11}",asset):
        original = ((source.hostname in {"youtube.com","www.youtube.com","m.youtube.com"} and
                     ((source.path == "/watch" and parse_qs(source.query).get("v") == [asset]) or
                      source.path in {"/shorts/"+asset,"/live/"+asset})) or
                    (source.hostname == "youtu.be" and source.path == "/"+asset))
        player, label = "https://www.youtube-nocookie.com/embed/"+asset, "YouTube"
    elif provider == "tiktok" and re.fullmatch(r"[0-9]{16,20}",asset):
        original = (source.hostname in {"www.tiktok.com","tiktok.com"}
                    and re.fullmatch(r"/@[A-Za-z0-9_.]+/(video|photo)/"+asset+r"/?",source.path))
        player, label = "https://www.tiktok.com/player/v1/"+asset, "TikTok"
    else:
        return ""
    if not original:
        return ""
    title, credit = required(item,"title"), required(item,"credit")
    return ('<figure class="source-media"><div class="embed-shell '+provider+'"><iframe loading="lazy" '
            'title="'+escape(title,quote=True)+'" src="'+escape(player,quote=True)+'" '
            'referrerpolicy="strict-origin-when-cross-origin" allow="encrypted-media; fullscreen; picture-in-picture" allowfullscreen>'
            '</iframe></div><figcaption>'+escape(credit)+' · '+anchor(item["url"],"Open original on "+label)
            +'</figcaption></figure>')


def media_item(item):
    kind = item.get("type")
    if kind == "embed":
        return provider_embed(item)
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


def art_name(row):
    choices = sorted(p.stem for p in ART_DIR.glob("*.svg") if SLUG.fullmatch(p.stem))
    override = row.get("illustration")
    if override and override in choices:
        return override
    if not choices:
        return ""
    digest = sha256(row["slug"].encode()).hexdigest()
    return choices[int(digest[:8],16) % len(choices)]


def art(row, depth, preview):
    name = art_name(row)
    prefix = depth+"art/" if preview else "/assets/commons/"
    bg = ("url("+prefix+name+".svg)" if name else
          "repeating-conic-gradient(from 22deg,#ce865d 0 25%,#f2cc91 0 50%,#34584f 0 75%,#7c5482 0)")
    return ('<span aria-hidden="true" class="art-panel" style="background-image:'+bg+'"></span>'
            '<span class="art-caption">School Commons illustration</span>')


DISCUSSION = {
    "watercolor-resist-summer-camp": "Ask students to predict what will happen to a pastel line under a wash. Paint across two small squares, one with pastel and one without. Which marks are easiest to see after the paper dries?",
    "cartoon-skeleton-drawing": "Have partners point to one joint in each drawing. Ask them to sketch the same character waving. Which bones moved together and which stayed still?",
    "fourth-grade-clay-pots": "Invite one student to describe a pot without naming its color or pointing. Can a partner find it from the description of the rim, sides and base alone?",
    "fold-a-nine-panel-story": "Pause after the third reveal and ask readers what they expect next. Let the artist move one clue to a different panel. How did that change the prediction?",
    "cube-tessellation-art": "Give partners a flat cube net. Ask them to mark two edges they think will meet, then fold to test. Where would they move a shape to carry the pattern around the corner?",
    "cartoon-still-life-shading": "Keep the paper model still and move the light. Ask students to mark the edge of the shadow twice. Which lines belong to the drawing on the paper, and which changed with the light?",
}


def article(row, records, preview):
    href = (lambda slug: "../" + slug + "/index.html") if preview else (lambda slug: "/" + ROOT + slug + "/")
    provider = urlsplit(row["source_url"]).hostname or ""
    label = ("Open original on YouTube" if provider in {"youtube.com","www.youtube.com","m.youtube.com","youtu.be"}
             else "Open original on TikTok" if provider in {"www.tiktok.com","tiktok.com"}
             else "Open original post")
    source = '<a class="source-action" href="'+escape(row["source_url"],quote=True)+'">'+label+'</a>'
    attribution = ""
    if provider == "artedguru.com" or provider.endswith(".artedguru.com"):
        attribution = ' · ' + anchor("https://www.firehousepublications.com/", "Firehouse Publications")
    parts = ['<div class="creator-line"><span>By <strong>' + escape(row["creator"]) + '</strong>' +
             attribution + '</span>' + source + '</div>']
    media = [html for item in row.get("media", []) if (html := media_item(item))]
    parts.extend(media)
    answer = '<p class="advisor-lede">' + escape(row["answer"]) + '</p>'
    if row.get("intro"):
        answer += '<p>' + escape(row["intro"]) + '</p>'
    if media:
        parts.append('<div class="note-body">'+answer+'</div>')
    else:
        parts.append('<div class="activity-hero"><div>'+answer+'</div><figure>'+art(row,"../",preview)+'</figure></div>')
    directions = []
    if prompt := DISCUSSION.get(row["slug"]):
        directions.append('<section><h2>Classroom discussion</h2><p>'+escape(prompt)+'</p></section>')
    if row.get("materials"):
        directions.append('<section class="materials"><h2>Materials</h2>'+items("ul",map(escape,row["materials"]))+'</section>')
    if row.get("steps"):
        directions.append('<section><h2>Steps</h2>'+items("ol",map(escape,row["steps"]))+'</section>')
    if directions:
        parts.append('<div class="directions">'+''.join(directions)+'</div>')
    if row.get("takeaways"):
        parts.append('<section class="note-body"><h2>What to notice</h2>'
                     +items("ul",map(escape,row["takeaways"]))+'</section>')
    related = []
    for slug in dict.fromkeys(row.get("related", [])):
        if slug != row["slug"] and slug in records and (
                preview or (records[slug].get("status") == "approved" and cleared(records[slug], "activity-text"))):
            related.append(anchor(href(slug), records[slug]["title"]))
    if related:
        parts.append('<section class="companions"><h2>Related activities</h2>'+items("ul",related)+'</section>')
    return ''.join(parts)


def layout(title, description, body, slug, preview, records):
    depth = "../" if slug else ""
    home = depth + "index.html" if preview else "/" + ROOT
    canon = BASE + "/" + ROOT + (slug + "/" if slug else "")
    discovery = ('<meta name="robots" content="noindex,nofollow,noarchive">' if preview else
                 '<link rel="canonical" href="' + canon + '"><meta property="og:url" content="' + canon + '">')
    if preview:
        css = '<link rel="stylesheet" href="' + depth + 'styles.css">'
        nav = '<header class="preview-head"><div class="wrap">' + anchor(home, "School Commons") + '</div></header>'
        footer = ''
    else:
        css = '<link rel="stylesheet" href="/assets/styles.css">'
        nav = ('<header><div class="wrap nav"><a class="brand" href="/"><img src="/assets/schools-logo-transparent.png" alt="Schools In My City"></a>'
               '<button class="menu-btn" aria-controls="site-nav" aria-expanded="false" onclick="this.setAttribute(\'aria-expanded\', document.body.classList.toggle(\'nav-open\'))">Menu</button>'
               '<nav id="site-nav" aria-label="Main navigation">' + ''.join(anchor(link, name) for link, name in
               [("/k12.html","K–12"),("/college.html","College"),("/services.html","Services"),("/states/","States"),("/guides.html","Guides"),(home,"School Commons"),("/blueprint.html","My Student Blueprint")]) + '</nav></div></header>')
        footer = '<footer><div class="wrap">' + anchor("/editorial-standards.html","Editorial standards") + ' · ' + anchor("/contact.html","Contact") + '</div></footer>'
    if not preview:
        hub = BASE + "/" + ROOT
        schema = {"@context":"https://schema.org", "@type":"LearningResource" if slug else "CollectionPage",
                  "name":title, "description":description, "url":canon, "inLanguage":"en-US"}
        if slug:
            source = records[slug]
            schema.update({"isPartOf":{"@type":"CollectionPage","url":hub,"name":"The School Commons"},
                           "isBasedOn":{"@type":"CreativeWork","url":source["source_url"],
                                        "creator":{"@type":"Person","name":source["creator"]}}})
        else:
            schema["hasPart"] = [{"@type":"LearningResource","name":item["title"],"url":hub+key+"/"}
                                 for key,item in records.items()]
        discovery += '<script type="application/ld+json">'+json.dumps(schema).replace("<",r"\u003c")+'</script>'
    breadcrumb = '<nav aria-label="Breadcrumb">' + anchor(home, "The School Commons") + '</nav>' if slug else ''
    sheet = '<link rel="stylesheet" href="'+(depth+'commons.css' if preview else '/assets/commons/commons.css')+'">'
    heading = ('<div class="activity-head"><h1>'+escape(title)+'</h1></div>' if slug else
               '<section class="landing-head"><h1>'+escape(title)+'</h1><p class="landing-intro">'+escape(INTRO)+'</p></section>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + escape(title) + ' | Schools In My City</title><meta name="description" content="' + escape(description, quote=True) + '">'
            + discovery + css + sheet + '</head><body class="commons-screen">' + MARKER + '<a class="skip" href="#content">Skip to activity content</a>' + nav
            + '<main id="content" class="wrap commons">' + breadcrumb + heading + body + '</main>' + footer + '</body></html>')


def render_pages(folder, records, preview):
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder/"art" if preview else folder.parent/"assets"/"commons"
    dest.mkdir(parents=True,exist_ok=True)
    for name in {art_name(row) for row in records.values()} - {""}:
        target = dest/(name+".svg")
        if target.resolve() != (ART_DIR/target.name).resolve():
            shutil.copyfile(ART_DIR/target.name,target)
    sheet = (folder if preview else dest)/"commons.css"
    if sheet.resolve() != (ART_DIR/"commons.css").resolve():
        shutil.copyfile(ART_DIR/"commons.css",sheet)
    links = []
    featured = ""
    featured_slug = None
    candidates = sorted(records.values(), key=lambda r: not r.get("featured",False))
    for candidate in candidates:
        players = [provider_embed(m) for m in candidate.get("media",[]) if m.get("type") == "embed"]
        player = next((value for value in players if value), "")
        if player:
            featured_slug = candidate["slug"]
            href = featured_slug + '/index.html' if preview else '/' + ROOT + featured_slug + '/'
            featured = ('<section class="featured-project" aria-labelledby="featured-title">'+player+
                        '<div><p class="gallery-creator">By '+escape(candidate["creator"])+'</p><h2 id="featured-title">'+
                        escape(candidate["title"])+'</h2><p>'+escape(candidate["answer"])+'</p>'
                        '<a class="source-action" data-activity-link href="'+escape(href,quote=True)+'">Read the project notes</a></div></section>')
            break
    for slug, row in records.items():
        href = slug + '/index.html' if preview else '/' + ROOT + slug + '/'
        if slug != featured_slug:
            links.append('<li><a data-activity-link class="gallery-card" href="'+escape(href,quote=True)+'">'+art(row,"",preview)+
                         '<span class="gallery-title">'+escape(row["title"])+'</span><span class="gallery-creator">By '+
                         escape(row["creator"])+'</span></a></li>')
        target = folder / slug / "index.html"
        target.parent.mkdir(exist_ok=True)
        target.write_text(layout(row["title"], row["answer"], article(row, records, preview), slug, preview, records), encoding="utf-8")
    body = featured + ('<ul class="gallery">'+''.join(links)+'</ul>' if links else '')
    (folder / "index.html").write_text(layout("The School Commons", INTRO, body, "", preview, records), encoding="utf-8")


def path_for(route):
    url = urlsplit(route)
    if (url.scheme or url.netloc or url.query or url.fragment or not route.startswith("/") or "//" in route
            or not re.fullmatch(r"/[a-z0-9./_-]*", route) or ".." in PurePosixPath(route).parts):
        raise ValueError(f"Unsupported editorial placement: {route}")
    result = route.lstrip("/") + ("index.html" if route.endswith("/") else "")
    if not result.endswith(".html"):
        raise ValueError(f"Editorial placement must point to a page: {route}")
    return result


def insert_nav(src, path):
    menu = re.search(r'<header\b[^>]*>.*?<nav\b[^>]*>(.*?)</nav>', src, re.S | re.I)
    if not menu:
        raise ValueError(f"Missing header nav in {path}")
    if 'href="/school-commons/"' in menu[1]:
        return src
    blueprint = re.search(r'<a\b[^>]*href=["\'][^"\']*blueprint(?:\.html)?["\']', menu[1], re.I)
    idx = menu.start(1) + blueprint.start() if blueprint else menu.end(1)
    return src[:idx] + START + anchor("/" + ROOT, "School Commons") + END + src[idx:]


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
            src = insert_nav(src, path)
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


    # Include legacy pages and generated directories without touching breadcrumbs,
    # activity pages, footer content, or the separate draft preview.
    for file in site.rglob("*.html"):
        if file.is_symlink() or site / ROOT in file.parents:
            continue
        path = file.relative_to(site).as_posix()
        if path in nav_paths:
            continue
        original = file.read_bytes()
        head, close, rest = original.partition(b"</header>")
        if not close or b"<nav" not in head:
            continue
        header = head.decode("utf-8")
        if enabled:
            updated = insert_nav(header + "</header>", path).removesuffix("</header>")
        else:
            updated = header.replace(START + anchor("/" + ROOT, "School Commons") + END, "")
        if updated != header:
            file.write_bytes(updated.encode("utf-8") + close + rest)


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
