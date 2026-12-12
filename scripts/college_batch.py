"""Queue and assemble independent campus research files without changing live pages.

python scripts/college_batch.py --site STAGE --coverage COVERAGE --workers 6
python scripts/college_batch.py --site STAGE --coverage COVERAGE --combine a.json b.json --out proposed.json

Run from the repository root after colleges.py. Review the proposed registry,
copy it into content/college-profiles-local.json, rebuild and verify navigation.
This helper never generates prose or marks a published page verified.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from render_college_guides import REGISTRY, unique_keys


def read(path):
    return json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, required=True)
    parser.add_argument('--coverage', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--combine', type=Path, nargs='+')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if bool(args.combine) != bool(args.out) or args.workers < 1:
        parser.error('Use --combine with --out. Workers must be positive.')
    profiles = read(Path(REGISTRY))
    notes = read(Path('content/college-local.json'))
    holds = read(Path('content/college-status-review.json'))
    inventory = read(args.site / 'content/college_inventory_nationwide.json')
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
        def priority(uid):
            row, route = work[uid]
            return (route not in cards, uid in notes, -cards[route], row['stateCode'], uid)
        for number, uid in enumerate(sorted(work, key=priority)):
            row, route = work[uid]
            print(json.dumps(dict(worker=number % args.workers + 1, unitid=uid, name=row['name'],
                                  route=route, cards=cards[route], existing_note=notes.get(uid),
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
    with args.out.open('x',encoding='utf8') as dest:
        json.dump(profiles,dest,indent=2,ensure_ascii=False)
        dest.write('\n')
    print(f'{len(added)} candidates, {len(added-notes.keys())} previously uncovered, {len(added & notes.keys())} upgrades')


if __name__ == '__main__':
    main()
