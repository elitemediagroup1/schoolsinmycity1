"""Queue and assemble independent campus research files without changing live pages.

python scripts/college_batch.py --site STAGE --coverage COVERAGE --workers 6
python scripts/college_batch.py --site STAGE --coverage COVERAGE --workers 2 --state NY --state NJ --group-by-state --hd2025 HD2025.zip --unflagged
python scripts/college_batch.py --site STAGE --coverage COVERAGE --combine a.json b.json --out proposed.json

Run from the repository root after colleges.py. Review the proposed registry,
copy it into content/college-profiles-local.json, rebuild and verify navigation.
This helper never generates prose or marks a published page verified.
With --hd2025, hd2025_leads lists only changed or additional research URLs
for exact campus matches. Inspect them before citing. The inventory, routes
and earlier leads retain their original vintage. Review any original HTML
before deciding whether a campus can use the generic template upgrade.
"""
import argparse
import csv
import io
import zipfile
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from render_college_guides import REGISTRY, unique_keys, validate_profiles
from colleges import RESOURCES, external


def read(path):
    return json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique_keys)


def new_leads(row, campus):
    """Keep separate, campus-reported leads beyond the baseline directory."""
    fields = {**RESOURCES, 'application': 'APPLURL', 'veterans': 'VETURL', 'athletics': 'ATHURL'}
    seen = set((campus.get('resources') or {}).values())
    leads = {}
    for topic, column in fields.items():
        candidate = external(row.get(column) or '')
        if candidate and candidate not in seen:
            leads[topic] = candidate
            seen.add(candidate)
    return leads


def compare_directory(archive, inventory):
    """Flag HD2025 identity changes as research leads, never as editorial or closures."""
    with zipfile.ZipFile(archive) as data:
        (member,) = [n for n in data.namelist() if Path(n).name.lower() == 'hd2025.csv']
        rows = csv.DictReader(io.StringIO(data.read(member).decode('utf-8-sig')))
        latest = {}
        for row in rows:
            if row['UNITID'] in latest:
                raise ValueError('Duplicate UNITID in HD2025')
            latest[row['UNITID']] = row
    flags, leads = {}, {}
    for campus in inventory:
        uid = campus['unitid']
        row = latest.get(uid)
        issues = []
        if not row:
            issues.append('missing_in_hd2025')
        else:
            if row['STABBR'] != campus['stateCode']:
                issues.append('state_changed')
            if row['INSTNM'].strip() != campus['name']:
                issues.append('name_changed')
            if any(row[k] != '1' for k in ('CYACTIVE','OPENPUBL','DEGGRANT')):
                issues.append('confirm_operating_status_and_scope')
        if issues:
            flags[uid] = dict(issues=issues, name=(row or {}).get('INSTNM'),
                              state=(row or {}).get('STABBR'), closure_field=(row or {}).get('CLOSEDAT'))
        else:
            leads[uid] = new_leads(row, campus)
    return flags, leads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--coverage', type=Path, required=True)
    parser.add_argument('--hd2025', type=Path, help='Optional NCES HD2025.zip for identity and status flags')
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--state', type=str.upper, action='append', help='Limit the research queue to a state code (repeatable)')
    parser.add_argument('--group-by-state', action='store_true', help='Keep each state with one worker and balance by pending campus count')
    parser.add_argument('--unflagged', action='store_true', help='Omit HD2025 identity exceptions from this selection only')
    parser.add_argument('--combine', type=Path, nargs='+')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if bool(args.combine) != bool(args.out) or args.workers < 1:
        parser.error('Use --combine with --out. Workers must be positive.')
    if args.combine and (args.state or args.group_by_state or args.unflagged):
        parser.error('State and identity filters apply to queue selection only.')
    if args.unflagged and not args.hd2025:
        parser.error('--unflagged requires --hd2025')
    profiles = read(Path(REGISTRY))
    notes = read(Path('content/college-local.json'))
    holds = read(Path('content/college-status-review.json'))
    inventory = read(args.site / 'content/college_inventory_nationwide.json')
    states = set(args.state or ())
    if states - {r['stateCode'] for r in inventory}:
        parser.error('Use state codes present in the campus inventory.')
    flags, leads = compare_directory(args.hd2025, inventory) if args.hd2025 else ({}, {})
    available = {}
    for filename in ('remaining-colleges.jsonl', 'individualized-editorial.jsonl'):
        with (args.coverage / filename).open(encoding='utf8') as stream:
            for row in map(json.loads, stream):
                if row['entity'] == 'college':
                    available[row['id']] = row
    cards = Counter()
    for path in Path('states').glob('**/index.html'):
        cards.update(re.findall(r'href="(/colleges/[^"]+/)"[^>]*>Explore College', path.read_text()))
    work = {}
    for row in inventory:
        uid = row['unitid']
        if uid in profiles or uid in holds or uid not in available or row.get('status_review'):
            continue
        route = '/' + row['path'].removesuffix('index.html')
        if available[uid]['route'] != route or available[uid]['name'] != row['name']:
            raise ValueError(f'Reconcile name or route for {uid}')
        work[uid] = (row,route)
    if not args.combine:
        work = {uid: pair for uid, pair in work.items()
                if (not states or pair[0]['stateCode'] in states)
                and not (args.unflagged and uid in flags)}
        owners = {}
        if args.group_by_state:
            sizes = Counter(row['stateCode'] for row, _ in work.values())
            loads = [0] * args.workers
            for state in sorted(sizes, key=lambda code: (-sizes[code], code)):
                worker = min(range(args.workers), key=loads.__getitem__)
                owners[state] = worker + 1
                loads[worker] += sizes[state]

        def priority(uid):
            row, route = work[uid]
            return (route not in cards, uid in notes, -cards[route], row['stateCode'], uid)
        for number, uid in enumerate(sorted(work, key=priority)):
            row, route = work[uid]
            worker = owners.get(row['stateCode'], number % args.workers + 1)
            print(json.dumps(dict(worker=worker, unitid=uid, name=row['name'], city=row['city'],
                                  original_html=Path(row['path']).is_file(),
                                  hd2025_leads=leads.get(uid, {}),
                                  route=route, cards=cards[route], existing_note=notes.get(uid),
                                  hd2025_review=flags.get(uid),
                                  leads=available[uid].get('reported_topic_links', {})), ensure_ascii=False))
        return
    added = set()
    for file in args.combine:
        for uid, item in read(file).items():
            if uid not in work or uid in added:
                raise ValueError(f'{file}: duplicate, held, stale or already covered ID {uid}')
            row, route = work[uid]
            if (item['route'],item['name']) != (route,row['name']):
                raise ValueError(f'{file}: campus mismatch for {uid}')
            if item.get('template_sha256'):
                digest = hashlib.sha256(Path(row['path']).read_bytes()).hexdigest()
                if digest != item['template_sha256']:
                    raise ValueError(f'{file}: compare current edits for {uid}')
            added.add(uid)
            profiles[uid] = item
    # Catch bad citation indices, missing sections and duplicates before creating
    # the replacement registry. Rendering enriches older guides in memory only.
    validate_profiles(deepcopy(profiles), inventory)
    with args.out.open('x',encoding='utf8') as dest:
        json.dump(profiles,dest,indent=2,ensure_ascii=False)
        dest.write('\n')
    print(f'{len(added)} candidates, {len(added-notes.keys())} previously uncovered, {len(added & notes.keys())} upgrades')


if __name__ == '__main__':
    main()
