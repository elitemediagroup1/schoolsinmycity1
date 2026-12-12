"""Select uncovered research records or preflight researched notes before merging.

Examples (unzip the nationwide-editorial-coverage artifact into coverage first):
  python scripts/editorial_batch.py school --coverage coverage --state WA --list-districts --limit 10
  python scripts/editorial_batch.py school --coverage coverage --state WA --district 5307710 --limit 40
  python scripts/editorial_batch.py school --coverage coverage --validate drafts/*.json

Selection emits the artifact's exact IDs, routes and source leads as JSON Lines.
Validation is local and read-only. Source authority, currency and whether a
piece answers a useful local question still require editorial review.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit


REGISTRIES = {
    "school": ("school",),
    "city": ("capital", "west", "midwest", "south", "northeast"),
    "college": ("college", "college-profiles"),
}
QUEUES = {"school": "k12-schools", "city": "cities", "college": "colleges"}


def unique_keys(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)


def fingerprint(text):
    return " ".join(text.casefold().split())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("entity", choices=REGISTRIES)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--content", type=Path, default=Path("content"), help="registries from the current branch head")
    parser.add_argument("--state", action="append", default=[], help="two-letter state code (repeatable)")
    parser.add_argument("--list-districts", action="store_true",
                        help="rank public districts by uncovered school count; includes reported source leads")
    parser.add_argument("--sector", choices=["Public", "Private"], help="select a K–12 school sector")
    parser.add_argument("--district", help="seven-digit public NCES district ID")
    parser.add_argument("--limit", type=int, help="maximum selection size")
    parser.add_argument("--validate", type=Path, nargs="+", metavar="BATCH", help="validate all proposed files together")
    args = parser.parse_args()
    if args.list_districts and (args.entity != "school" or args.validate or args.sector == "Private"):
        parser.error("--list-districts is for selecting uncovered public school records")
    if args.sector and args.entity != "school":
        parser.error("--sector applies only to school records")
    if args.district and (args.entity != "school" or len(args.district) != 7 or not args.district.isdigit()):
        parser.error("--district requires school and a seven-digit NCES district ID")
    if args.limit is not None and (args.limit < 1 or args.validate):
        parser.error("--limit must be positive and applies only to selection")

    occupied, answers = set(), {}
    for group in REGISTRIES[args.entity]:
        for key, note in read(args.content / f"{group}-local.json").items():
            occupied.add(key)
            for item in [note, *note.get("additional_answers", [])]:
                if item.get("text"):
                    answers[fingerprint(item["text"])] = key
    review = args.content / f"{args.entity}-status-review.json"
    if review.exists():
        occupied.update(read(review))

    queue = args.coverage / f"remaining-{QUEUES[args.entity]}.jsonl"
    states = {state.upper() for state in args.state}
    ids = set()
    districts = {}
    with queue.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            key = row["id"]
            if key in occupied or (states and row["state"] not in states):
                continue
            if args.sector and row["sector"] != args.sector:
                continue
            if args.district and not key.startswith("public-" + args.district):
                continue
            if args.list_districts:
                nces = row.get("nces_id", "")
                if row["sector"] != "Public" or len(nces) != 12 or not nces.isdigit():
                    continue
                lea = nces[:7]
                district = districts.setdefault((row["state"], lea), {
                    "state": row["state"], "district_id": lea, "district": row.get("district"),
                    "uncovered_schools": 0, "reported_websites": set(),
                })
                district["uncovered_schools"] += 1
                if row.get("school_website_candidate"):
                    district["reported_websites"].add(row["school_website_candidate"])
                continue
            ids.add(key)
            if not args.validate:
                print(line.rstrip("\n"))
                if len(ids) == args.limit:
                    break

    if args.list_districts:
        ranked = sorted(districts.values(), key=lambda d: (-d["uncovered_schools"], d["state"], d["district_id"]))
        for district in ranked[:args.limit]:
            sites = sorted(district.pop("reported_websites"))
            print(json.dumps({**district, "distinct_reported_websites": len(sites),
                              "school_website_candidates": sites[:3]}, ensure_ascii=False))

    if args.validate:
        checked = set()
        for path in args.validate:
            batch = read(path)
            if not isinstance(batch, dict) or not batch:
                raise ValueError(f"Empty or invalid batch: {path}")
            for key, note in batch.items():
                if key not in ids or key in checked:
                    raise ValueError(f"{path}: ineligible or repeated {args.entity} ID: {key}")
                for item in [note, *note.get("additional_answers", [])]:
                    for field in ("heading", "text", "source_label", "source_url"):
                        if not isinstance(item.get(field), str) or not item[field].strip():
                            raise ValueError(f"{path}: {key} missing {field}")
                    url = urlsplit(item["source_url"])
                    if url.scheme != "https" or not url.hostname or url.username or url.password:
                        raise ValueError(f"{path}: invalid source URL for {key}")
                    body = fingerprint(item["text"])
                    if body in answers:
                        raise ValueError(f"{path}: {key} repeats the answer for {answers[body]}")
                    answers[body] = key
                checked.add(key)
        print(f"Verified {len(checked)} proposed {args.entity} records against current registries and {queue.name}")


if __name__ == "__main__":
    main()
