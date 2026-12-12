"""Inventory individualized guidance and its outstanding research against the built directory.

Run after verify_directory.py. JSON Lines queues use the same entity IDs as the
renderer. Generating a new snapshot is read-only with respect to the site.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from cities import SOURCE as CENSUS_DOWNLOAD
from render_college_guides import REGISTRY, load_profiles, verify_guide
from colleges import MEDAILLE_ARCHIVE, MEDAILLE_CLOSURE_DATE, MEDAILLE_CLOSURE_SOURCE
from k12_directory import attach_school_notes
from render_directory import CITY_EDITORIAL_BATCHES, city_route, load_city_notes, make_localities, read_json
from verify_directory import build_revisions, check_note, read_page


FILES = {
    'city': 'remaining-cities.jsonl',
    'school': 'remaining-k12-schools.jsonl',
    'college': 'remaining-colleges.jsonl',
    'covered': 'individualized-editorial.jsonl',
    'reviewed': 'reviewed-status-exceptions.jsonl',
    'legacy': 'legacy-colleges-outside-ipeds-scope.jsonl',
}

# Pending records still require research and remain in their normal queue.
PENDING_STATUSES = {'pending_successor_id'}
CONFIRMED_STATUSES = {
    'school': {'closed'},
    'college': {'closed', 'closure_announced', 'merged', 'degree_programs_ended', 'system_administrative_office'},
}


def url(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username and not parsed.password:
            return value.strip()
    except ValueError:
        pass
    return None


class PilotExcerpt(HTMLParser):
    """Read the editorial heading, answer and citations in the original pilot answer block."""
    def __init__(self):
        super().__init__()
        self.heading = []
        self.paragraphs = []
        self.tag = None
        self.sources = []

    def handle_starttag(self, tag, attrs):
        if tag in ('h2', 'p'):
            self.tag = tag
        if tag == 'a' and self.tag == 'p':
            href = url(dict(attrs).get('href'))
            if href and urlsplit(href).hostname not in ('schoolsinmycity.com', 'www.schoolsinmycity.com'):
                self.sources.append(href)

    def handle_data(self, text):
        if self.tag == 'h2':
            self.heading.append(text)
        if self.tag == 'p':
            self.paragraphs.append(text)

    def handle_endtag(self, tag):
        if tag == self.tag:
            self.tag = None


def pilot_notes(root):
    notes, unverified = {}, []
    for file in sorted(root.glob('states/*/cities/*/k12/index.html')):
        route = file.relative_to(root)
        key = f'{route.parts[1]}/{route.parts[3]}'
        # Target the original authored answer ahead of its common questions. A map
        # link, footer link, College Navigator row or nearby guide never qualifies.
        match = re.search(r'<div class="wrap advocate-layout">\s*<main>(.*?)'
                          r'(?:<div class="qa-list"|</main>)', file.read_text(encoding='utf-8'), re.S)
        if not match:
            continue
        excerpt = PilotExcerpt()
        excerpt.feed(match[1])
        heading = ''.join(excerpt.heading).strip()
        if heading and ''.join(excerpt.paragraphs).strip() and excerpt.sources:
            notes[key] = {'origin': 'pilot_city_page', 'file': route.as_posix(), 'heading': heading,
                          'sources': sorted(set(excerpt.sources))}
        else:
            unverified.append(key)
    return notes, unverified


def citation(note, filename):
    return {'origin': 'editorial_registry', 'file': filename, 'heading': note['heading'],
            'sources': [note['source_url']]}


def city_coverage(root, site, states):
    registry = load_city_notes(root/'content', states)
    notes = defaultdict(list)
    batches = {}
    for group in CITY_EDITORIAL_BATCHES:
        filename = f'content/{group}-local.json'
        path = root / filename
        if path.is_file():
            rows = read_json(path)
            batches[group] = len(rows)
            for key, row in rows.items():
                notes[key].append(citation(row, filename))
                notes[key].extend(citation(answer, filename) for answer in row.get('additional_answers', []))
    pilot, unverified = pilot_notes(root)
    for key, entry in pilot.items():
        notes[key].append(entry)
    valid_keys = {p['state_slug']+'/'+p['slug'] for places in states.values() for p in places}
    unknown = notes.keys() - valid_keys
    if unknown:
        raise ValueError(f'Editorial cities absent from the build: {sorted(unknown)}')
    # Existing QA checks registry notes. Check embedded pilot notes on the staged
    # page too, including each source for a multi-source answer.
    for key, entry in pilot.items():
        page = read_page(site,entry['file'])
        for source in entry['sources']:
            check_note(page,entry['file'],{'heading':entry['heading'],'source_url':source})
    detail = {'registry_by_batch': batches, 'registry_cities': len(registry),
              'sourced_pilot_city_pages': len(pilot), 'pilot_registry_overlap': sorted(pilot.keys() & registry.keys()),
              'pilot_answer_blocks_without_source': unverified}
    college_topics = {key for key, note in registry.items() if note.get('topic') == 'college'}
    return notes, detail, college_topics


def write_line(stream, row):
    stream.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')


def school_id(row):
    return f'{row["sector"].lower()}-{row["id"]}'


def load_status_reviews(root, entity, inventory, notes):
    path = root/'content'/f'{entity}-status-review.json'
    if not path.exists():
        return {}

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'Duplicate key {key!r} in {path}')
            result[key] = value
        return result

    reviews = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_keys)
    if not isinstance(reviews, dict):
        raise ValueError(f'Expected reviews keyed by inventory ID in {path}')
    if overlap := reviews.keys() & notes.keys():
        raise ValueError(f'{entity} status reviews overlap completed notes: {sorted(overlap)}')
    for ident, review in reviews.items():
        if ident not in inventory or not isinstance(review, dict) or review.get('name') != inventory[ident]['name']:
            raise ValueError(f'{path}: inventory ID/name mismatch for {ident}')
        sources = review.get('source_urls')
        reason = review.get('reason')
        if (not isinstance(review.get('status'), str) or review['status'] not in CONFIRMED_STATUSES[entity] | PENDING_STATUSES
                or not isinstance(reason, str) or not reason.strip()
                or not isinstance(sources, list) or not sources or not all(url(source) for source in sources)):
            raise ValueError(f'{path}: invalid status or missing evidence for {ident}')
    return reviews


def collect(root, site, cities, schools, colleges, checked, output):
    state_notes = read_json(root/'content/state-local.json')
    school_file = root/'content/school-local.json'
    attach_school_notes(schools,school_file)
    school_notes = read_json(school_file) if school_file.is_file() else {}
    profiles = load_profiles(root, colleges)
    tracker = {}
    college_file = root/'content/college-local.json'
    college_notes = read_json(college_file) if college_file.exists() else {}
    legacy = {row['path']: row for row in read_json(root/'content/college_inventory_three_state.json')}
    states, grouped, unmatched = make_localities(cities,schools,colleges)
    notes, pilot_detail, college_topics = city_coverage(root,site,states)
    totals = defaultdict(Counter)
    per_state = defaultdict(lambda: defaultdict(Counter))
    flags, years = Counter(), defaultdict(Counter)
    sectors = defaultdict(Counter)
    school_by_id = {school_id(r): r for r in schools}
    college_by_id = {r['unitid']: r for r in colleges}
    if len(schools)!=len(school_by_id) or len(colleges)!=len(college_by_id):
        raise ValueError('Nonunique school or college identifier')
    school_reviews = load_status_reviews(root, 'school', school_by_id, school_notes)
    college_reviews = load_status_reviews(root, 'college', college_by_id, college_notes)
    if missing := college_notes.keys()-college_by_id.keys():
        raise ValueError(f'Unknown college editorial UNITIDs: {sorted(missing)}')
    # Require exact agreement with the verifier and sources for this build, so a
    # stale report cannot silently publish a queue for different input files.
    expected = {'states': len(states), 'census_and_existing_localities':len(cities),
                'school_source_links_found': len(schools),'college_inventory_records': len(colleges),
                'verified_state_notes': len(state_notes),'verified_capital_notes':pilot_detail['registry_by_batch'].get('capital',0),
                'regional_city_notes':sum(v for k,v in pilot_detail['registry_by_batch'].items() if k!='capital'),
                'verified_school_notes':len(school_notes)}
    for field, value in expected.items():
        if checked.get(field) != value:
            raise ValueError(f'Coverage report disagrees on {field}: expected {value}, received {checked.get(field)}')
    if checked.get('school_records_by_sector')!=dict(Counter(r['sector'] for r in schools)):
        raise ValueError('Coverage report disagrees on public/private school totals')
    output.mkdir(parents=True,exist_ok=True)
    with ExitStack() as stack:
        files={key:stack.enter_context((output/name).open('w',encoding='utf-8')) for key,name in FILES.items()}

        def save(entity,state,row,evidence,review=None):
            if review:
                row['status_review'] = review
            if evidence:
                status, destination = 'individualized_editorial', 'covered'
                row['editorial_evidence'] = evidence
            elif review and review['status'] in CONFIRMED_STATUSES[entity]:
                status, destination = 'reviewed_status_exception', 'reviewed'
            else:
                status, destination = 'awaiting_individualized_editorial', entity
            totals[entity][status]+=1
            per_state[state][entity][status]+=1
            row.update(entity=entity,state=state,editorial_status=status)
            write_line(files[destination],row)
            return status

        placements={'schools':{},'colleges':{}}
        for state, places in sorted(states.items()):
            state_slug=places[0]['state_slug']
            state_note=state_notes.get(state_slug)
            if state_note:
                save('state',state,{'id':state_slug,'route':'/states/'+state_slug+'/'},
                     [citation(state_note,'content/state-local.json')])
            for place in sorted(places,key=lambda p:p['slug']):
                base=city_route(place)
                city_id=state_slug+'/'+place['slug']
                kind='mailing_locality' if place.get('postal') else ('census_place' if place.get('geoid') else 'existing_locality')
                flags['cities_'+kind]+=1
                source=url(place.get('source_url'))
                coordinates=place.get('latitude') is not None and place.get('longitude') is not None
                if not coordinates:
                    flags['cities_without_reference_coordinates']+=1
                if not source:
                    flags['cities_without_direct_geography_source']+=1
                local_schools=grouped['schools'].get(base,[])
                local_colleges=grouped['colleges'].get(base,[])
                # Direct authority websites are research leads, never evidence that a
                # district policy applies to every family associated with this place.
                authorities=sorted({u for r in local_schools if (u:=url(r.get('website')))})[:3]
                if not authorities:
                    flags['cities_without_school_website_candidate']+=1
                save('city',state,{
                    'id':city_id,'name':place['name'],
                    'route':base+('colleges/' if city_id in college_topics else 'k12/'), 'geography':kind,
                    'geoid':place.get('geoid'), 'has_reference_coordinates':coordinates,
                    'geography_source_url':source,'school_website_candidates':authorities,
                    'local_k12_records':len(local_schools),'local_college_records':len(local_colleges),
                    'prior_copy':'pilot_answer_without_source' if city_id in pilot_detail['pilot_answer_blocks_without_source'] else None,
                },notes.get(city_id,[]))
                for row in local_schools:
                    placements['schools'][school_id(row)] = (base+'k12/',city_id,kind)
                for row in local_colleges:
                    placements['colleges'][row['unitid']]=(city_id,kind)
            for row in unmatched['schools'].get(state,[]):
                reason='missing_address_locality' if not (row.get('city') or '').strip() else 'unresolved_address_locality'
                placements['schools'][school_id(row)]=('/states/'+state_slug+'/k12/',None,reason)
            for row in unmatched['colleges'].get(state,[]):
                reason='missing_address_locality' if not (row.get('city') or '').strip() else 'unresolved_address_locality'
                placements['colleges'][row['unitid']]=(None,reason)
        if placements['schools'].keys()!=school_by_id.keys() or placements['colleges'].keys()!=college_by_id.keys():
            raise ValueError('One or more records has no recognized city or state placement')
        for ident,row in sorted(school_by_id.items(),key=lambda item:(item[1]['state'],item[0])):
            route,city_id,geo=placements['schools'][ident]
            site_url=url(row.get('website'))
            directory_source=url(row.get('url'))
            flags['k12_'+geo]+=1
            if not site_url:
                flags['k12_without_listed_school_website']+=1
            if not directory_source:
                flags['k12_without_directory_source']+=1
            years['k12_'+row['sector'].lower()][str(row.get('year') or 'unknown')]+=1
            note=school_notes.get(ident)
            review=school_reviews.get(ident)
            if review and review['status'] in PENDING_STATUSES:
                flags['k12_pending_status_reconciliation']+=1
            status=save('school',row['state'],{
                'id':ident,'nces_id':row['id'],'sector':row['sector'],'name':row['name'],
                'address_locality':row.get('city') or None,'city_id':city_id,'geography':geo,
                'route':route+'#school-'+ident,'district':row.get('district') or None,
                'source_vintage':row.get('year') or None,'directory_source_url':directory_source,
                'school_website_candidate':site_url,
                **{field:row[field] for field in ('state_school_id','state_district_id')
                   if row['sector']=='Public' and row.get(field)},
            },[citation(note,'content/school-local.json')] if note else [],review)
            sectors[row['sector']][status]+=1
        for ident,row in sorted(college_by_id.items(),key=lambda item:(item[1]['stateCode'],item[0])):
            state=row['stateCode']
            path=row['path']
            city_id,geo=placements['colleges'][ident]
            existing=path in legacy
            college_source=url(row.get('source'))
            resources = row.get('resources') or {}
            institution_url = url(resources.get('website'))
            # These are IPEDS-reported research leads. Coverage still requires an authored, cited answer.
            research_links = {topic: candidate for topic in ('admissions', 'aid', 'calculator', 'access')
                              if (candidate := url(resources.get(topic))) and candidate != institution_url}
            note=college_notes.get(ident)
            review=college_reviews.get(ident)
            if existing:
                flags['colleges_with_legacy_profiles']+=1
            if not institution_url:
                flags['colleges_without_listed_website']+=1
            if not college_source:
                flags['colleges_without_directory_source']+=1
            flags['colleges_'+geo]+=1
            years['college'][str(row.get('vintage') or 'unknown')]+=1
            if note:
                check_note(read_page(site,path),path,note)
            profile = profiles.get(ident)
            evidence = [citation(note,'content/college-local.json')] if note else []
            if profile:
                if review:
                    raise ValueError(f'Profile on held college {ident}')
                verify_guide((site/path).read_text(encoding="utf8"),ident,profile)
                evidence.append({'origin':'full_profile','file':REGISTRY,'heading':profile.get('question') or note['heading'],
                                 'sources':[u for _,u in profile['sources']]})
            tracker[ident] = {
                'route':'/'+path.removesuffix('index.html'),
                'status':('verified_full' if profile else 'status_review' if review else
                          'short_answer_only' if note else 'needs_review'),
                'checked':profile['checked'] if profile else None,
                'citations': [u for e in evidence for u in e['sources']] or (review or {}).get('source_urls',[]),
            }
            status=save('college',state,{
                'id':ident,'name':row['name'],'route':'/'+path.removesuffix('index.html'),
                'city_id':city_id,'address_locality':row.get('city') or None,'geography':geo,
                'existing_content':'legacy_institution_profile' if existing else 'ipeds_directory_profile',
                'source_vintage':row.get('vintage') or None,'directory_source_url':college_source,
                'institution_website_candidate':institution_url, 'reported_topic_links':research_links,
            },evidence,review)
            if existing:
                flags[{'individualized_editorial':'legacy_colleges_with_new_sourced_note',
                       'awaiting_individualized_editorial':'legacy_colleges_needing_source_review',
                       'reviewed_status_exception':'legacy_colleges_with_reviewed_exception'}[status]]+=1
        for path in sorted(legacy.keys()-{r['path'] for r in colleges}):
            row=legacy[path]
            flags['legacy_college_routes_outside_ipeds_scope']+=1
            status = {'status': 'outside_current_ipeds_import'}
            if path == MEDAILLE_ARCHIVE.as_posix():
                status = {'status': 'closed', 'closure_date': MEDAILLE_CLOSURE_DATE, 'source_url': MEDAILLE_CLOSURE_SOURCE}
            write_line(files['legacy'],{'name':row['name'],'state':row['state'],'route':'/'+path.removesuffix('index.html'),
                       'present_in_site':(site/path).is_file(), **status})
    def counts(values):
        covered=values['individualized_editorial']
        remaining=values['awaiting_individualized_editorial']
        reviewed=values['reviewed_status_exception']
        return {'total':covered+remaining+reviewed,'individualized_editorial':covered,
                'remaining':remaining,'reviewed_status_exceptions':reviewed}
    legacy_total=flags['colleges_with_legacy_profiles']
    new_profiles=len(colleges)-legacy_total
    (output/'college-profile-tracker.json').write_text(json.dumps(tracker,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    new_authored=len(college_notes.keys() | profiles.keys())-flags['legacy_colleges_with_new_sourced_note']
    summary={
        'schema_version':2,'generated_utc':datetime.now(timezone.utc).isoformat(),
        'repository':os.environ.get('GITHUB_REPOSITORY'), **build_revisions(),
        'workflow_run_id':os.environ.get('GITHUB_RUN_ID'),'workflow_run_attempt':os.environ.get('GITHUB_RUN_ATTEMPT'),
        'totals':{entity:counts(values) for entity,values in sorted(totals.items())},
        'k12_by_sector':{sector:counts(values) for sector,values in sorted(sectors.items())},
        'college_full_profiles':{'file':'college-profile-tracker.json',
                                 'counts':dict(Counter(t['status'] for t in tracker.values()))},
        'college_profile_reconciliation':{
            'existing_legacy_profiles':legacy_total,
            'legacy_with_registered_editorial':flags['legacy_colleges_with_new_sourced_note'],
            'legacy_with_prior_copy_needing_source_review':flags['legacy_colleges_needing_source_review'],
            'legacy_with_reviewed_status_exception':flags['legacy_colleges_with_reviewed_exception'],
            'new_profiles_with_registered_editorial':new_authored,
            'new_directory_fact_profiles_without_registered_editorial':new_profiles-new_authored,
            'legacy_routes_outside_ipeds_inventory':flags['legacy_college_routes_outside_ipeds_scope'],
        },
        'states':{k:{e:counts(v) for e,v in sorted(groups.items())} for k,groups in sorted(per_state.items())},
        'source_vintages':{k:dict(v) for k,v in sorted(years.items())},'data_quality':dict(sorted(flags.items())),
        'city_editorial_reconciliation':pilot_detail,'files':FILES,
        'definitions':{
            'individualized_editorial':'A specifically attributed local question and answer with a source, keyed to this entity. A city or state answer never gives credit to its individual schools.',
            'remaining':'Records still requiring individual research, including unresolved successor IDs. A remaining college can have an older bespoke profile identified by existing_content.',
            'reviewed_status_exceptions':'Historical directory records with individually sourced evidence of closure, merger, discontinued degree programs or an administrative office. They stay in the directory total and the reviewed exception artifact and receive zero editorial credit.',
            'school_id':'Public CCD and private PSS IDs retain leading zeros and use public-/private- prefixes, exactly as in school-local.json. College IDs are IPEDS UNITIDs.',
            'source_candidates':'Directory URLs and reported school or institution sites are research starting points, not evidence of a particular enrollment, program, transport or admissions claim.',
            'geography':'Census places, the existing Staten Island locality, and additional addresses found on school/college records. Mailing localities are distinct from municipal boundaries and attendance zones. Unresolved school localities use the state K–12 page.',
            'k12_scope':'NCES public and private school survey records for the 50 states in the vintages shown. Private survey participation and address coverage limit completeness. Records do not establish current operating status.',
            'college_scope':'IPEDS HD2024 active, open-to-the-public, degree-granting institutions in the 50 states. Non-degree training schools, territories, DC, and sites without a separate IPEDS record are outside this denominator.',
            'census_download_configured':CENSUS_DOWNLOAD,
            'city_editorial_destination':'The city K–12 or college guide, based on the topic. Coverage does not imply editorial for every category.',
        },
        'artifact':{'workflow':'nationwide-directory.yml','name':'nationwide-editorial-coverage',
                    'selection':'Use the latest successful run for the target branch/commit; confirm commit and source vintages before starting a new batch.'},
    }
    (output/'editorial-coverage.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for option in ('root','site','cities','schools','verified-coverage','output'):
        parser.add_argument('--'+option,type=Path,required=True)
    args=parser.parse_args()
    summary=collect(args.root, args.site, read_json(args.cities),read_json(args.schools),
                    read_json(args.site/'content/college_inventory_nationwide.json'),
                    read_json(args.verified_coverage),args.output)
    print('### Individual editorial coverage\n')
    print('| Entity | Sourced editorial | Remaining | Reviewed exceptions | Directory total |\n|---|---:|---:|---:|---:|')
    for entity,values in summary['totals'].items():
        print(f"| {entity} | {values['individualized_editorial']:,} | {values['remaining']:,} | {values['reviewed_status_exceptions']:,} | {values['total']:,} |")


if __name__=='__main__':
    main()
