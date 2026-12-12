"""Exercise the actual School Commons renderer in Chromium at three phone sizes.

Install Playwright and its Chromium browser as shown in commons-preview-test.yml.
All fixtures and rendered HTML are ephemeral. To check an additional private
local preview, pass --preview-dir; never point that option at a public server.
"""
import argparse
import base64
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "scripts/school_commons.py"
HOST = "https://schoolsinmycity.com"
NAV_PAGES = ("blueprint.html", "contact.html", "index.html", "guides.html", "k12.html", "college.html", "services.html", "states/index.html")
WIDTHS = (320, 375, 430)
APPROVED = "paper-fold-test"
DRAFT = "draft-practice-test"
OBSERVATION = "look-at-the-fold-test"
YOUTUBE_ID = "SIMCFIXTURE"
TIKTOK_ID = "7000000000000000000"
PROVIDER_NAMES = {"youtube": "YouTube", "tiktok": "TikTok"}
PROVIDER_HOSTS = {"www.youtube-nocookie.com", "www.youtube.com", "www.tiktok.com"}
BLOCKED = "uncleared-asset.invalid"
ASSET_HOST = "https://assets.example.invalid"
PIXEL = bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b")

# A 32×32 green frame encoded into a one-second synthetic VP8/WebM clip.
CLIP = base64.b64decode(
    "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAJAEU2bdLpNu4tTq4QVSalmU6yBoU27"
    "i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEcTbuMU6uEHFO7a1OsggIq7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAVSalmsCrXsYMPQkBNgIxMYXZmNjAuNy4xMDBXQYxMYXZmNjAuNy4xMDBEiYhAj0AAAAAAABZUrmvBrgEAAAAAAAA4"
    "14EBc8WIixDvsyCJd2ucgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4ImwgSC6gSCagQISVMNn/HNzn2PAgGfI"
    "mUWjh0VOQ09ERVJEh4xMYXZmNjAuNy4xMDBzc9djwItjxYiLEO+zIIl3a2fIoUWjh0VOQ09ERVJEh5RMYXZjNjAuMjAu"
    "MTAwIGxpYnZweGfIokWjiERVUkFUSU9ORIeUMDA6MDA6MDEuMDAwMDAwMDAwAAAfQ7Z1QIfngQCjvYEAAIAQAwCdASog"
    "ACAAAEcIhYWIhYSIAgICdaoD+AP6AghZDL0A/v1u8//itYdZxf+K3//TZPFXjP/piwCjlYEA+gCxAQAFEKwAGAAYWC/0"
    "AAhwAKOVgQH0ALEBAAUQrAAYABhYL/QACHAAo5WBAu4AsQEABRCsABgAGFgv9AAIcAAcU7trkbuPs4EAt4r3gQHxggGd"
    "8IED"
)

def record(slug):
    return {"slug": slug, "title": slug.replace("-", " ").capitalize(), "creator": "Fixture teacher",
            "answer": "Follow this synthetic paper-fold activity to test the school project page.",
            "source_url": "https://example.org/synthetic-classroom-resource",
            "materials": ["Sheet of scrap paper"], "steps": ["Fold the sheet.", "Open it to see the crease."],
            "media": [{"type": "image", "url": f"https://{BLOCKED}/draft.jpg", "alt": "Blocked image",
                       "rights": {"use": "website-image", "status": "pending"}}]}


def synthetic_embed(provider, asset_id):
    source = ("https://www.youtube.com/watch?v="+asset_id if provider=="youtube"
              else "https://www.tiktok.com/@fixture/video/"+asset_id)
    return {"type":"embed","provider":provider,"asset_id":asset_id,"url":source,
            "credit":"Fixture teacher","title":"Synthetic "+PROVIDER_NAMES[provider]+" video",
            "rights":{"use":"website-embed","status":"approved","provider":provider,
                      "asset_id":asset_id,"reference":"synthetic-authorized-embed"}}


def stored(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"activities": data}), encoding="utf-8")
    return path


def generate(site, registry, *options, valid=True):
    result = subprocess.run([sys.executable, str(RENDERER), "--site", str(site), "--registry", str(registry),
                             *map(str, options)], capture_output=True, text=True)
    if valid and result.returncode:
        raise AssertionError("Renderer failed: " + result.stderr)
    if not valid and (result.returncode == 0 or "uncleared activity" not in result.stderr):
        raise AssertionError("Registry accepted missing publication rights or failed for another reason")


def seed_site(site, source=ROOT, extra=()):
    site.mkdir()
    for path in (*NAV_PAGES, "editorial-standards.html",
                 "assets/styles.css", "assets/schools-logo-transparent.png", "sitemap.xml", *extra):
        target = site / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / path, target)


def nav_gate(site, expected):
    for name in NAV_PAGES:
        found = '<a href="/school-commons/">School Commons</a>' in (site/name).read_text(encoding="utf-8")
        assert found == expected, f"Commons navigation gate failed on {name}"
    assert (site / "school-commons/index.html").exists() == expected
    assert ("school-commons" in (site/"sitemap.xml").read_text(encoding="utf-8")) == expected


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(root):
    handler = functools.partial(QuietHandler, directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def assert_viewport(page, width):
    page.wait_for_load_state("load")
    expect(page.locator("main h1")).to_be_visible()
    expect(page.locator('meta[name="viewport"]')).to_have_attribute("content","width=device-width,initial-scale=1")
    try:
        page.wait_for_function(
            "(w) => innerWidth === w && document.documentElement.scrollWidth <= w + 1",
            arg=width, timeout=4000,
        )
    except Exception:
        geometry = page.evaluate("""() => ({width:innerWidth, client:document.documentElement.clientWidth,
            scroll:document.documentElement.scrollWidth, elements:[...document.querySelectorAll('body *')]
            .map(e=>[e.tagName,e.className,e.getBoundingClientRect().right,e.getBoundingClientRect().width])
            .filter(v=>v[2]>document.documentElement.clientWidth+1).sort((a,b)=>b[2]-a[2]).slice(0,12)})""")
        raise AssertionError(f"Viewport overflow on {page.url} at {width}px: {geometry}")



def check_preview(page, origin, location, width, synthetic):
    response = page.goto(origin + location)
    assert response and response.ok
    assert_viewport(page, width)
    def private():
        tokens = {s.strip().lower() for s in page.locator('meta[name="robots"]').get_attribute("content").split(",")}
        assert {"noindex","nofollow","noarchive"} <= tokens
        expect(page.locator('link[rel="canonical"]')).to_have_count(0)
    private()
    links = page.locator("main [data-activity-link]").evaluate_all("(links) => links.map(a => a.href)")
    assert links, "Expected an activity in private preview"
    for href in links:
        assert href.startswith(origin + "/"), "Preview index linked outside the isolated test server"
        assert page.goto(href).ok
        private()
        assert_viewport(page, width)
        if synthetic and href.endswith(f"/{OBSERVATION}/index.html"):
            expect(page.get_by_text("Look at where the paper crease casts a shadow.",exact=True)).to_be_visible()
        elif synthetic or page.get_by_role("heading",name="Materials",exact=True).count():
            expect(page.get_by_role("heading", name="Materials", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Steps", exact=True)).to_be_visible()
            expect(page.locator("main ol li").first).to_be_visible()
        if synthetic:
            expect(page.locator('main a[href="https://example.org/synthetic-classroom-resource"]')).to_have_count(1)
            assert BLOCKED not in page.content()
            if href.endswith(f"/{DRAFT}/index.html"):
                expect(page.locator("main img,main video,main iframe")).to_have_count(0)
        page.locator('nav[aria-label="Breadcrumb"] a').click()
        assert urlsplit(page.url).path == location


def check_native_player(page, provider, asset, source):
    prefix = {"youtube":"https://www.youtube-nocookie.com/embed/", "tiktok":"https://www.tiktok.com/player/v1/"}[provider]
    frame = page.locator(f'main iframe[src*="{asset}"]')
    expect(frame).to_have_count(1)
    expect(frame).to_be_visible()
    parts = urlsplit(frame.get_attribute("src"))
    assert parts._replace(query="").geturl() == prefix + asset, f"Incorrect official player for {asset}"
    assert parse_qs(parts.query).get("autoplay", ["0"]) == ["0"]
    assert "autoplay" not in (frame.get_attribute("allow") or "").casefold()
    assert (frame.get_attribute("title") or "").strip(), "Missing accessible player title"
    expect(page.locator("main").locator(f'a[href="{source}"]').first).to_be_visible()
    return frame


def check_public(page, origin, site, width, player_requests):
    page.goto(origin + "/school-commons/")
    assert_viewport(page, width)
    menu = page.get_by_role("button", name="Menu")
    expect(menu).to_be_visible()
    menu.click()
    expect(menu).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#site-nav").get_by_role("link", name="School Commons")).to_be_visible()
    assert_viewport(page, width)
    menu.click()
    expect(menu).to_have_attribute("aria-expanded","false")
    page.locator(f'main [data-activity-link][href="/school-commons/{APPROVED}/"]').click()
    expect(page).to_have_url(origin + f"/school-commons/{APPROVED}/")
    assert_viewport(page, width)
    expect(page.locator('link[rel="canonical"]')).to_have_attribute("href", HOST+f"/school-commons/{APPROVED}/")
    assert "noindex" not in " ".join(page.locator('meta[name="robots"]').evaluate_all("(tags) => tags.map(t => t.content)"))
    expect(page.locator("main img")).to_have_count(1)
    image = page.get_by_role("img", name="Synthetic folded paper")
    image.scroll_into_view_if_needed()
    expect(image).to_be_visible()
    page.wait_for_function("document.querySelector('main img').naturalWidth > 0")
    expect(page.locator("main figure").filter(has=image).locator("figcaption")).to_contain_text("Fixture credit")
    video = page.locator("main video")
    expect(video).to_have_count(1)
    assert video.evaluate("v => v.controls && v.playsInline && !v.autoplay")
    video.scroll_into_view_if_needed()
    video.evaluate("v => { v.textTracks[0].mode='showing'; }")
    expect(video.locator('track[kind="captions"]')).to_have_attribute("srclang","en")
    page.wait_for_function("document.querySelector('main video').textTracks[0].cues?.length > 0")
    video.evaluate("async v => { v.muted=true; await v.play(); }")
    page.wait_for_function("document.querySelector('main video').currentTime > 0")
    page.get_by_text("Video transcript",exact=True).click()
    expect(page.get_by_text("A green square fills the frame.",exact=True)).to_be_visible()
    assert BLOCKED not in page.content() and DRAFT not in page.content() and "MISMATCHED0" not in page.content()
    expect(page.locator("main iframe")).to_have_count(2)
    expect(page.locator("button[data-player]")).to_have_count(0)
    for provider, asset in (("youtube",YOUTUBE_ID),("tiktok",TIKTOK_ID)):
        source = synthetic_embed(provider,asset)["url"]
        frame = check_native_player(page, provider, asset, source)
        frame.scroll_into_view_if_needed()
        expect(page.frame_locator(f'iframe[src*="{asset}"]').locator("p")).to_have_text("Synthetic player")
        assert any(asset in url for url in player_requests), "Expected a provider request for the visible frame"
    assert_viewport(page,width)
    for url in page.locator("a[href]").evaluate_all("(links) => links.map(a => a.href)"):
        parts = urlsplit(url)
        if not url.startswith(origin + "/"):
            assert parts.scheme == "https"
            continue
        path = site / unquote(parts.path.lstrip("/"))
        if path.is_dir():
            path = path / "index.html"
        assert path.is_file(), f"Broken generated link at {parts.path}"
    page.locator('nav[aria-label="Breadcrumb"] a').click()
    assert urlsplit(page.url).path == "/school-commons/"


def run(private_preview, chrome, source):
    with TemporaryDirectory(prefix="commons-mobile-") as td:
        temp = Path(td)
        site = temp / "site"
        preview = temp / "private"
        registry = temp / "source/content/school-commons.json"
        empty = stored(registry, [])
        seed_site(site, source)
        generate(site, empty)
        nav_gate(site, False)
        approved = record(APPROVED)
        approved.update(status="approved", related=[DRAFT], related_routes=["/guides.html"],
                        rights={"use":"activity-text","status":"approved","reference":"synthetic-text-check"})
        approved["media"].append({"type":"image","url":ASSET_HOST+"/fold.gif","credit":"Fixture credit",
                                  "alt":"Synthetic folded paper",
                                  "rights":{"use":"website-image","status":"approved","reference":"synthetic-image-check"}})
        def grant(use, **scope):
            return {"use":use,"status":"approved","reference":"synthetic-media-check",**scope}
        approved["media"].append({"type":"video","scope":"clip","url":ASSET_HOST+"/clip.webm","credit":"Fixture video credit",
                                  "transcript":"A green square fills the frame.","captions_url":ASSET_HOST+"/clip.vtt",
                                  "rights":grant("website-video",scope="clip",presentation="inline-playback"),
                                  "transcript_rights":grant("website-transcript",scope="clip"),
                                  "captions_rights":grant("website-captions",scope="clip")})
        mismatched = {**approved["media"][-1], "scope":"full", "url":f"https://{BLOCKED}/full.webm"}
        approved["media"].append(mismatched)
        for provider, asset in (("youtube",YOUTUBE_ID),("tiktok",TIKTOK_ID)):
            approved["media"].append(synthetic_embed(provider,asset))
        mismatch = synthetic_embed("youtube","MISMATCHED0")
        mismatch["rights"]["asset_id"] = YOUTUBE_ID
        approved["media"].append(mismatch)
        bad_source = synthetic_embed("youtube",YOUTUBE_ID)
        bad_source["url"] = "https://www.youtube.com/watch?v=MISMATCHED0"
        approved["media"].append(bad_source)
        observation = record(OBSERVATION)
        observation.update(kind="observation",status="approved",rights=approved["rights"],
                           takeaways=["Look at where the paper crease casts a shadow."])
        observation.pop("steps")
        observation.pop("materials")
        draft = record(DRAFT)
        generate(site, stored(registry,[draft]),valid=False)
        nav_gate(site, False)
        stored(registry,[approved,observation])
        generate(site, registry, "--drafts", stored(temp/"private-input.json",[draft]), "--preview-output", preview)
        nav_gate(site, False)
        generate(site, registry)
        nav_gate(site, True)
        assert not (site/"school-commons"/DRAFT).exists()
        assert DRAFT not in (site/"sitemap.xml").read_text()
        assert f'/school-commons/{APPROVED}/' in (site/"guides.html").read_text()
        servers = []
        try:
            public_server, public_origin = serve(site)
            servers.append(public_server)
            draft_server, draft_origin = serve(preview)
            servers.append(draft_server)
            if private_preview:
                other_server, other_origin = serve(private_preview)
                servers.append(other_server)
            with sync_playwright() as automation:
                browser = automation.chromium.launch(executable_path=chrome)
                for width in WIDTHS:
                    context = browser.new_context(viewport={"width":width, "height":812}, is_mobile=True,
                                                  has_touch=True, device_scale_factor=2)
                    forbidden = []
                    player_requests = []
                    def intercept(route):
                        url = route.request.url
                        if url == ASSET_HOST+"/fold.gif":
                            route.fulfill(content_type="image/gif",body=PIXEL)
                        elif url in (ASSET_HOST+"/clip.webm",ASSET_HOST+"/clip.vtt"):
                            is_video = url.endswith(".webm")
                            route.fulfill(content_type="video/webm" if is_video else "text/vtt",
                                          headers={"Access-Control-Allow-Origin":"*"},
                                          body=CLIP if is_video else "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nA green square.\n")
                        elif urlsplit(url).hostname in PROVIDER_HOSTS:
                            player_requests.append(url)
                            route.fulfill(content_type="text/html",body="<title>Fixture</title><p>Synthetic player</p>")
                        elif urlsplit(url).hostname == "127.0.0.1":
                            route.continue_()
                        else:
                            if urlsplit(url).hostname == BLOCKED:
                                forbidden.append(url)
                            route.abort()
                    context.route("**/*", intercept)
                    page = context.new_page()
                    check_preview(page,draft_origin,"/index.html",width,True)
                    page.goto(public_origin + "/blueprint.html")
                    page.locator("header .menu-btn").click()
                    hub = page.locator('header nav a[href="/school-commons/"]')
                    expect(hub).to_have_count(1)
                    expect(hub).to_be_visible()
                    hub.click()
                    expect(page.locator("h1")).to_have_text("The School Commons")
                    check_public(page,public_origin,site,width,player_requests)
                    if private_preview:
                        check_preview(page,other_origin,"/index.html",width,False)
                    assert not forbidden, "Uncleared media made a network request"
                    context.close()
                    print(f"Chromium {width}px: preview, mobile navigation, media, overflow and links passed", flush=True)
                browser.close()
        finally:
            for server in servers:
                server.shutdown()
                server.server_close()
        generate(site,stored(registry,[]))
        nav_gate(site,False)
        assert f'/school-commons/{APPROVED}/' not in (site/"guides.html").read_text()


# Fixed source links are independent of the registry so an accidental video swap is caught.
PILOT_SOURCES = {
    "watercolor-resist-summer-camp": ("tiktok", "7112590859752770858", ""),
    "fourth-grade-clay-pots": ("tiktok", "7085864978716085546", ""),
    "cartoon-skeleton-drawing": ("youtube", "TtbAC6B6QD0", "cartoon-skeletons"),
    "fold-a-nine-panel-story": ("youtube", "RTpMIhW7ZUE", "a-story-unfolds"),
    "cube-tessellation-art": ("youtube", "0UamHlcQ0bI", "3d-tessellations"),
    "cartoon-still-life-shading": ("youtube", "Sz6BRyES-Cw", "contorted-cartoons"),
}


def pilot_sources(rows):
    for slug, (provider, asset, lesson) in PILOT_SOURCES.items():
        row = rows[slug]
        source = ("https://www.youtube.com/watch?v=" + asset if provider == "youtube"
                  else "https://www.tiktok.com/@madewith_hope/video/" + asset)
        article = "https://www.artedguru.com/home/" + lesson if lesson else source
        assert row["source_url"] == article, slug
        assert row["creator"] == ("Eric Gibbons" if lesson else "Hope Holcer"), slug
        assert row["status"] == row["rights"]["status"] == "approved", slug
        assert row["rights"]["use"] == "activity-text" and row["rights"]["reference"], slug
        match = [m for m in row["media"] if m.get("type") == "embed" and m.get("asset_id") == asset]
        assert len(match) == 1, slug
        item = match[0]
        assert item["url"] == source and item["provider"] == provider, slug
        assert all(item["rights"].get(key) == val for key,val in
                   {"use":"website-embed", "provider":provider, "asset_id":asset, "status":"approved"}.items()), slug
        assert item["rights"]["reference"] and item["title"].strip() and item["credit"].strip(), slug
        yield slug, provider, asset, source, article


def run_pilot(chrome, source):
    """Exercise approved content without contacting creators' accounts from CI."""
    registry = ROOT / "content/school-commons.json"
    rows = {row["slug"]:row for row in json.loads(registry.read_text())["activities"]}
    pilots = list(pilot_sources(rows))
    paths = {u.strip("/") + ("index.html" if u == "/" else "/index.html" if u.endswith("/") else "")
             for row in rows.values() for u in row.get("related_routes", [])}
    with TemporaryDirectory(prefix="commons-pilot-") as td:
        site = Path(td) / "site"
        paths.add("colleges/new-york/index.html")
        seed_site(site, source, sorted(paths))
        generate(site, registry)
        nav_gate(site, True)
        for slug, *unused in pilots:
            for route in rows[slug].get("related_routes", []):
                name = route.strip("/") + ("/index.html" if route.endswith("/") else "")
                assert f'href="/school-commons/{slug}/"' in (site/name).read_text(), f"Missing placement: {route}"
        server, origin = serve(site)
        try:
            with sync_playwright() as automation:
                browser = automation.chromium.launch(executable_path=chrome)
                for width in (*WIDTHS, 390, 768, 1280):
                    context = browser.new_context(viewport={"width":width, "height":830},
                                                  is_mobile=width < 768, has_touch=width < 768)
                    blocked = []
                    def intercept(route):
                        target = urlsplit(route.request.url)
                        if target.hostname == "127.0.0.1":
                            route.continue_()
                        elif target.hostname in PROVIDER_HOSTS:
                            route.fulfill(content_type="text/html", body="<title>Official player test double</title>")
                        else:
                            blocked.append(route.request.url)
                            route.abort()
                    context.route("**/*", intercept)
                    page = context.new_page()
                    assert page.goto(origin + "/colleges/new-york/").ok
                    for selector in (".college-hero-copy", ".hero-search-panel", "#collegeSearch", "#collegeTagFilter"):
                        box = page.locator(selector).bounding_box()
                        assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1, (selector, width, box)
                    card = page.locator(".state-college-hero .rori-decision-card")
                    assert card.evaluate("""card => {
                        const bounds = card.getBoundingClientRect()
                        return bounds.left >= -1 && bounds.right <= innerWidth + 1 &&
                            [...card.children].every(child => {
                                const box = child.getBoundingClientRect()
                                return box.left >= bounds.left - 1 && box.right <= bounds.right + 1 &&
                                    box.bottom <= bounds.bottom + 1 && child.scrollWidth <= child.clientWidth + 1
                            })
                    }"""), f"College advisor content escaped its card at {width}px"
                    print(f"College search controls fit {width}px", flush=True)
                    assert page.goto(origin + "/school-commons/").ok
                    assert_viewport(page, width)
                    gallery = page.locator("a.gallery-card")
                    expect(gallery).to_have_count(len(rows) - 1)
                    expect(page.locator("main [data-activity-link]")).to_have_count(len(rows))
                    featured = page.locator("main iframe")
                    expect(featured).to_have_count(1)
                    check_native_player(page, "tiktok", "7112590859752770858", pilots[0][3])
                    expect(featured.first).to_be_visible()
                    cards = gallery.evaluate_all("(cards) => cards.map(card => [Math.round(card.getBoundingClientRect().x), Math.round(card.getBoundingClientRect().y)])")
                    if width < 700:
                        assert len({x for x,y in cards}) == 1, "Mobile gallery must form one column"
                    if width >= 1000:
                        assert len({x for x,y in cards}) >= 2, "Desktop gallery should use separate columns"
                    for slug,provider,asset,video_url,article_url in pilots:
                        card = page.locator(f'[data-activity-link][href="/school-commons/{slug}/"]')
                        if card.get_attribute('class') == 'gallery-card':
                            expect(card).to_contain_text(rows[slug]["creator"])
                        card.click()
                        assert_viewport(page,width)
                        expect(page.locator('link[rel="canonical"]')).to_have_attribute("href", HOST+f"/school-commons/{slug}/")
                        assert not page.locator('meta[name="robots"][content*="noindex" i]').count()
                        expect(page.get_by_role("heading", name=rows[slug]["title"], exact=True)).to_be_visible()
                        expect(page.locator("a.source-action")).to_have_attribute("href",article_url)
                        expect(page.locator("main iframe")).to_have_count(1)
                        frame = check_native_player(page,provider,asset,video_url)
                        assert frame.evaluate("(el) => Boolean(el.compareDocumentPosition(document.querySelector('.note-body')) & Node.DOCUMENT_POSITION_FOLLOWING)")
                        frame.scroll_into_view_if_needed()
                        frame_box = frame.bounding_box()
                        assert frame_box and frame_box["width"] >= 180 and frame_box["height"] >= 120
                        expect(page.locator("button[data-player], main video")).to_have_count(0)
                        if rows[slug].get("kind") == "observation":
                            expect(page.get_by_role("heading",name="What to notice")).to_be_visible()
                            expect(page.get_by_role("heading",name="Steps",exact=True)).to_have_count(0)
                        else:
                            expect(page.get_by_role("heading",name="Materials",exact=True)).to_be_visible()
                            expect(page.locator("main ol li").first).to_be_visible()
                        page.locator('nav[aria-label="Breadcrumb"] a').click()
                        assert urlsplit(page.url).path == "/school-commons/"
                    # Site CSS may reference fonts; no other media hosts may load.
                    assert not [u for u in blocked if urlsplit(u).hostname not in {"fonts.googleapis.com","fonts.gstatic.com"}], blocked
                    context.close()
                    print(f"Actual School Commons pilot passed at {width}px: {len(pilots)} original sources",flush=True)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview-dir",type=Path,help="Optional additional, locally held private preview")
    parser.add_argument("--chrome",help="Optional path to a local Chromium executable")
    parser.add_argument("--pilot", action="store_true", help="Test the actual approved creator registry")
    parser.add_argument("--site-source", type=Path, default=ROOT, help="Site checkout supplying existing pages")
    opts = parser.parse_args()
    if opts.pilot:
        run_pilot(opts.chrome, opts.site_source)
    else:
        run(opts.preview_dir,opts.chrome,opts.site_source)
