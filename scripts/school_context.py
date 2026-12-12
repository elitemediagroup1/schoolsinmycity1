"""Compare NCES records by reported grade spans or a shared street address."""
from collections import Counter, defaultdict
from html import escape
import re


GRADES = {'pre-k': -1, 'kindergarten': 0, **{str(n): n for n in range(1, 14)}}
EXCLUDED_STATUS = {'closed', 'inactive', 'future'}


def normalized(value):
    return ' '.join(str(value or '').casefold().split())


def ident(row):
    return row['sector'], row['id']


def grade(n):
    return {-1: 'pre-K', 0: 'kindergarten'}.get(n, f'grade {n}')


def grade_span(row):
    low, high = (GRADES.get(normalized(row.get(field))) for field in ('grade_low','grade_high'))
    return (low,high) if low is not None and high is not None and low <= high else None


def scopes(row):
    state, city, year = row['state'], normalized(row.get('city')), row['year']
    if row['sector'] == 'Public' and re.fullmatch(r'\d{12}',row['id']):
        # NCES defines the first seven digits of the public school ID as its LEA ID.
        # https://nces.ed.gov/ccd/commonfiles/aboutdata.asp
        district = ('district',state,year,row['id'][:7])
        return ([('district_city',*district[1:],city)] if city else []) + [district]
    if row['sector'] == 'Private' and city:
        return [('private_city',state,year,city)]
    return []


def street_key(row):
    street = normalized(row.get('street'))
    city = normalized(row.get('city'))
    postal = str(row.get('zip') or '').strip()
    if (not city or not re.fullmatch(r'\d{5}(?:-\d{4})?',postal) or not re.search(r'\d',street)
            or re.search(r'\bp\.?\s*o\.?\s*box\b|\bpost office box\b',street)):
        return None
    return row['sector'],row['state'],row['year'],city,postal[:5],street


def location(scope):
    return {
        'district_city':'the same public district and address locality',
        'district':'the same public district',
        'private_city':'private schools in the same address locality',
    }[scope[0]]


def reference(row, routes, include_city=False):
    label = escape(row['name'])
    if include_city and row.get('city'):
        label += ' (' + escape(row['city']) + ')'
    return '<a href="'+escape(routes[ident(row)],quote=True)+'">'+label+'</a>'


def count_examples(matches,routes,cross_city):
    # Row input is globally sorted by name. Show up to two examples regardless of
    # how many campuses share the same boundary grade, and disclose the full count.
    examples = [reference(row,routes,cross_city) for row in matches[:2]]
    if len(matches)>2:
        return f'{len(matches):,} schools, including '+' and '.join(examples)+','
    return ' and '.join(examples)


def transitions(row, bounds, school_scopes, starts, ends, routes):
    low, high = bounds
    options = []
    if high < 12:
        options.append(('next_grade',high+1,starts,'start',f'This school’s reported range ends at {grade(high)}.'))
    if low > 0:
        options.append(('earlier_grade',low-1,ends,'end',f'This school’s reported range starts at {grade(low)}.'))
    for scope in school_scopes:
        for kind, boundary, lookup, verb, intro in options:
            matches=lookup.get((scope,boundary))
            if not matches:
                continue
            examples=count_examples(matches,routes,scope[0]=='district')
            if len(matches)==1:
                verb += 's'
            return kind,(f'{intro} In the {escape(str(row["year"]))} records for {location(scope)}, '
                         f'{examples} {verb} at {grade(boundary)}.')
    return None


def span_difference(bounds, school_scopes, starts, ends, routes):
    low,high = bounds
    for scope in school_scopes:
        for lookup,boundary,index,verb in [(ends,high,0,'starts'),(starts,low,1,'ends')]:
            # Equal endpoints describe a genuine comparison only if the opposite
            # endpoint differs. Within a bucket the first school is alphabetical.
            for candidate in lookup.get((scope,boundary),()):
                other = grade_span(candidate)[index]
                if other == bounds[index]:
                    continue
                common = 'highest' if index==0 else 'lowest'
                peer = reference(candidate,routes,scope[0]=='district')
                return ('different_span',f'This campus and {peer} both list {grade(boundary)} as their {common} grade. '
                        f'This campus {verb} at {grade(bounds[index])} and the other {verb} at {grade(other)} '
                        f'in the records for {location(scope)}.')
    return None


def build_school_context(schools,routes):
    """Return card HTML and counts. Without an eligible comparison, a card is untouched."""
    starts,ends,streets=defaultdict(list),defaultdict(list),defaultdict(list)
    eligible = sorted((r for r in schools if r.get('year') and r.get('url') and ident(r) in routes
                       and normalized(r.get('status')) not in EXCLUDED_STATUS),
                      key=lambda r:(r['name'].casefold(),r['sector'],r['id']))
    for row in eligible:
        if (bounds:=grade_span(row)) is not None:
            for scope in scopes(row):
                starts[scope,bounds[0]].append(row)
                ends[scope,bounds[1]].append(row)
        if (address:=street_key(row)) is not None:
            streets[address].append(row)

    result,counts={},Counter()
    for row in eligible:
        comparison=None
        if (bounds:=grade_span(row)) is not None:
            school_scopes=scopes(row)
            comparison = (transitions(row,bounds,school_scopes,starts,ends,routes)
                          or span_difference(bounds,school_scopes,starts,ends,routes))
        if comparison is None:
            others=[r for r in streets.get(street_key(row),()) if ident(r)!=ident(row)]
            if others:
                peer=reference(others[0],routes)
                comparison=('shared_address',f'{peer} lists the same street address under a separate NCES school ID. '
                            'Confirm the school name and entrance when arranging a visit.')
        if comparison:
            kind,text=comparison
            result[ident(row)] = f'<p class="school-directory-comparison" data-comparison="{kind}">{text}</p>'
            counts[kind]+=1
    return result,counts
