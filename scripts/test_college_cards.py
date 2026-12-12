"""Check mobile card destinations and visible profile content in a staged build."""
from argparse import ArgumentParser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
from playwright.sync_api import sync_playwright
from render_college_guides import load_profiles, verify_guide


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check_destination(tab, site, uid, profile):
    href = profile["route"]
    assert tab.locator('h1:visible').count() == 1, uid
    assert tab.locator('link[rel=canonical]').get_attribute('href') == 'https://schoolsinmycity.com'+href
    assert tab.evaluate('document.documentElement.scrollWidth <= innerWidth'), uid
    assert tab.locator('a[href$="blueprint.html"]:visible').count(), uid
    assert tab.locator('#ask-rori:visible,a[href="/rori.html"]:visible').count(), uid
    verify_guide((site/href[1:]/'index.html').read_text(), uid, profile)
    if tab.locator('main.campus-profile .visit-card').count():
        lead = tab.locator('.visit-card p')
        assert lead.is_visible() and lead.inner_text() == tab.locator('#school-story h2, #campus-answer h2').first.inner_text(), uid
        assert tab.evaluate("""()=>[...document.querySelectorAll('.visit-card a')].every(
            a=>a.hash && document.getElementById(a.hash.slice(1)))"""), uid
    if isinstance(profile['sections'], dict):
        assert tab.locator('.campus-guide article:visible').count() == 7, uid
        assert tab.evaluate("""()=>[...document.querySelectorAll('.campus-guide nav a')].every(
            a=>a.hash && document.getElementById(a.hash.slice(1)))"""), uid
    else:
        assert tab.locator('.college-advice:visible').count(), uid


def check_directory(site, origin, browser, profiles, width):
    page = browser.new_page(viewport={'width': width, 'height': 820}, reduced_motion='reduce')
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
    for uid, profile in profiles.items():
        path = profile['route']
        directory = path.rsplit('/', 2)[0]+'/'
        assert page.goto(origin+directory).ok, directory
        link = page.locator(f'#ipeds-institutions a[href="{path}"]')
        assert link.count() == 1 and link.is_visible(), uid
        link.click(timeout=5000)
        page.wait_for_url(origin+path, timeout=5000)
        check_destination(page, site, uid, profile)
    page.close()
    print(f'{width}px · {len(profiles)} verified directory-to-profile journeys', flush=True)


def check(site, origin, browser, profiles, width):
    tab = browser.new_page(viewport={'width': width, 'height': 844}, reduced_motion='reduce')
    tab.route('**/*', lambda r: r.continue_() if r.request.url.startswith(origin + '/') else r.abort())
    routes = {p['route']:(uid,p) for uid,p in profiles.items()}
    seen, cards, external = set(), 0, set()
    for src in sorted(Path('states').glob('**/index.html')):
        if 'Explore College' not in src.read_text():
            continue
        assert tab.goto(origin+'/'+src.as_posix()).ok, src
        buttons = tab.locator('a[aria-label^="Explore College:"]')
        for i in range(buttons.count()):
            a = buttons.nth(i)
            assert a.is_visible(), (src,i)
            href = a.get_attribute('href')
            if href.startswith('https://'):
                external.add(href)
                continue
            assert href.startswith('/colleges/') and (site/href[1:]/'index.html').is_file(), (src,href)
            cards += 1
            if href not in routes or href in seen:
                continue
            uid, profile = routes[href]
            a.evaluate("a => a.scrollIntoView({block: 'center', behavior: 'instant'})")
            a.click(timeout=5000)
            tab.wait_for_url(origin+href, timeout=5000)
            check_destination(tab, site, uid, profile)
            seen.add(href)
            tab.go_back()
    tab.close()
    assert cards and seen, 'No card journeys exercised'
    print(f'{width}px · {cards} internal links · {len(seen)} full guides opened · external destinations {sorted(external)}')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--site', required=True, type=Path)
    parser.add_argument('--chrome')
    parser.add_argument('--widths', type=int, nargs='+', default=[375,1280])
    parser.add_argument('--directory', action='store_true', help='Use the state IPEDS links instead of legacy cards')
    parser.add_argument('--ids', nargs='+', help='Limit directory testing to these UNITIDs')
    args = parser.parse_args()
    if args.ids and not args.directory:
        parser.error('--ids requires --directory')
    inventory = json.loads((args.site/'content/college_inventory_nationwide.json').read_text())
    registry = load_profiles(Path.cwd(), inventory)
    if args.ids:
        registry = {uid:registry[uid] for uid in args.ids}
    if not registry:
        raise ValueError('No college profiles selected')
    test = check_directory if args.directory else check
    with ThreadingHTTPServer(('127.0.0.1',0), partial(QuietHandler, directory=str(args.site))) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as playwright:
                chromium = playwright.chromium.launch(executable_path=args.chrome)
                for width in args.widths:
                    test(args.site, 'http://127.0.0.1:'+str(server.server_port), chromium, registry, width)
                chromium.close()
        finally:
            server.shutdown()
