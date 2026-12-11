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
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "scripts/school_commons.py"
HOST = "https://schoolsinmycity.com"
NAV_PAGES = ("index.html", "guides.html", "k12.html", "college.html", "services.html", "states/index.html")
WIDTHS = (320, 375, 430)
APPROVED = "paper-fold-test"
DRAFT = "draft-practice-test"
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


def seed_site(site):
    site.mkdir()
    for path in (*NAV_PAGES, "editorial-standards.html", "contact.html", "blueprint.html",
                 "assets/styles.css", "assets/schools-logo-transparent.png", "sitemap.xml"):
        target = site / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target)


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
    assert page.evaluate("innerWidth") == width, "Mobile viewport meta tag missing or incorrect"
    size = page.evaluate("({scroll:document.documentElement.scrollWidth,client:document.documentElement.clientWidth})")
    assert size["scroll"] <= size["client"] + 1, f"Horizontal overflow at {width}px: {size}"
    expect(page.locator("main h1")).to_be_visible()


def check_preview(page, origin, location, width, synthetic):
    response = page.goto(origin + location)
    assert response and response.ok
    assert_viewport(page, width)
    def private():
        tokens = {s.strip().lower() for s in page.locator('meta[name="robots"]').get_attribute("content").split(",")}
        assert {"noindex","nofollow","noarchive"} <= tokens
        expect(page.locator('link[rel="canonical"]')).to_have_count(0)
    private()
    links = page.locator("main li a").evaluate_all("(links) => links.map(a => a.href)")
    assert links, "Expected an activity in private preview"
    for href in links:
        assert href.startswith(origin + "/"), "Preview index linked outside the isolated test server"
        assert page.goto(href).ok
        private()
        assert_viewport(page, width)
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


def check_public(page, origin, site, width):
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
    page.locator(f'main a[href="/school-commons/{APPROVED}/"]').click()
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
    assert BLOCKED not in page.content() and DRAFT not in page.content()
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


def run(private_preview, chrome):
    with TemporaryDirectory(prefix="commons-mobile-") as td:
        temp = Path(td)
        site = temp / "site"
        preview = temp / "private"
        registry = temp / "source/content/school-commons.json"
        empty = stored(registry, [])
        seed_site(site)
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
        draft = record(DRAFT)
        generate(site, stored(registry,[draft]),valid=False)
        nav_gate(site, False)
        stored(registry,[approved])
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
                    def intercept(route):
                        url = route.request.url
                        if url == ASSET_HOST+"/fold.gif":
                            route.fulfill(content_type="image/gif",body=PIXEL)
                        elif url in (ASSET_HOST+"/clip.webm",ASSET_HOST+"/clip.vtt"):
                            is_video = url.endswith(".webm")
                            route.fulfill(content_type="video/webm" if is_video else "text/vtt",
                                          headers={"Access-Control-Allow-Origin":"*"},
                                          body=CLIP if is_video else "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nA green square.\n")
                        elif urlsplit(url).hostname == "127.0.0.1":
                            route.continue_()
                        else:
                            if urlsplit(url).hostname == BLOCKED:
                                forbidden.append(url)
                            route.abort()
                    context.route("**/*", intercept)
                    page = context.new_page()
                    check_preview(page,draft_origin,"/index.html",width,True)
                    check_public(page,public_origin,site,width)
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview-dir",type=Path,help="Optional additional, locally held private preview")
    parser.add_argument("--chrome",help="Optional path to a local Chromium executable")
    opts = parser.parse_args()
    run(opts.preview_dir,opts.chrome)
