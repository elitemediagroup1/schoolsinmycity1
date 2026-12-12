"""Crawl a rendered static site and audit SEO and visible answer signals. Python 3.10+.

python scripts/audit_seo_aeo.py --site /tmp/site --output /tmp/audit --phase baseline
Pass --baseline-summary /path/to/summary.json for a rule-by-rule comparison.
"""
import argparse
from collections import Counter, defaultdict, deque
import csv
from functools import lru_cache
import gzip
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import sys
import tempfile
from urllib.parse import quote, unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET

from verify_directory import DOMAIN, NS, local_path

BASE = "https://" + DOMAIN
CAVEATS = [
    "This is a filesystem crawl of a particular build. HTTP responses, CDN redirects, response headers, external source availability and deployed robots settings require live verification.",
    "Reachability follows visible HTML links from the homepage. Sitemaps and JavaScript-driven search can expose additional pages. Links inside external provider frames are outside this audit.",
    "Question headings, early explanatory paragraphs and known sources are content signals. These checks do not establish answer accuracy, search indexing, ranking, rich-result eligibility or AI citations.",
    "Exact main-text duplicates and repeated openings with place names and numbers normalized identify candidates for reading. Entries sharing a legitimate disclaimer or directory format can look similar.",
    "Structured-data checks cover JSON-LD syntax, object types, and whether FAQ questions and answers appear in the supplied HTML. Full schema validation and JavaScript-injected markup are outside this static pass.",
    "Robots checks use groups for Googlebot and OAI-SearchBot in robots.txt and static robots meta tags. A crawl block can be intentional. Source recognition uses federal/educational domains and exact links in the site's editorial registries.",
]
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
HIDDEN = frozenset(("script", "style", "template", "noscript", "svg", "iframe"))
CHROME = frozenset(("nav", "header", "footer"))
SPACE = re.compile(r"\s+")
WORD = re.compile(r"[\w’'-]+")
QUESTION = re.compile(r"^(?:what|where|when|who|why|which|how|can|does|do|is|are|should|will)\b",re.I)


def clean(text):
    return SPACE.sub(" ",text).strip()


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest() if text else None


def display(route):
    return "/" + quote(route[:-10] if route == "index.html" or route.endswith("/index.html") else route, safe="/~!$&'()*+,;=:@")


def flatten(nodes):
    if isinstance(nodes,list):
        for node in nodes:
            yield from flatten(node)
    elif isinstance(nodes,dict):
        yield nodes
        for key,value in nodes.items():
            if key != "@context" and isinstance(value,(dict,list)):
                yield from flatten(value)


class Document(HTMLParser):
    """Collect metadata, links and visible reading content in one pass."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.titles = []
        self.metas = defaultdict(list)
        self.canonicals, self.links, self.blocks, self.schemas = [], [], [], []
        self.assets = set()
        self.image_alt_missing = 0
        self.ids = set()
        self.anchors_repeated = set()
        self.body_words, self.main_words = [], []
        self.has_main = False
        self.base = None
        self.lang = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        parent = self.stack[-1] if self.stack else None
        hidden = bool(parent and parent[1]) or tag in HIDDEN or "hidden" in a or a.get("aria-hidden") == "true" or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",a.get("style") or "",re.I))
        suppressed = bool(parent and parent[2]) or tag in CHROME
        main = bool(parent and parent[3]) or tag == "main" or a.get("role") == "main"
        self.has_main |= main
        if tag == "html":
            self.lang = a.get("lang")
        if tag == "base" and not self.base and a.get("href"):
            self.base = a["href"]
        if tag == "meta" and a.get("name"):
            self.metas[a["name"].lower()].append(a.get("content") or "")
        if tag == "link" and "canonical" in (a.get("rel") or "").lower().split():
            self.canonicals.append(a.get("href") or "")
        if tag == "img" and not hidden and "alt" not in a:
            self.image_alt_missing += 1
        if tag in ("img","source","script","video","audio","track") and a.get("src"):
            self.assets.add(a["src"])
        if tag == "link" and "stylesheet" in (a.get("rel") or "").lower().split() and a.get("href"):
            self.assets.add(a["href"])
        target_id = a.get("id") or (a.get("name") if tag == "a" else None)
        if target_id:
            if target_id in self.ids:
                self.anchors_repeated.add(target_id)
            self.ids.add(target_id)
        if tag in ("a","area") and not hidden and a.get("href"):
            self.links.append((a["href"],not suppressed,main))
        capture = None
        if tag == "title":
            self.titles.append([])
            capture = self.titles[-1]
        elif tag == "script" and (a.get("type") or "").lower().split(";")[0].strip() == "application/ld+json":
            self.schemas.append([])
            capture = self.schemas[-1]
        elif tag in {"h1","h2","h3","h4","h5","h6","p"} and not hidden and not suppressed:
            capture = []
            self.blocks.append((tag,capture,main))
        if tag not in VOID:
            self.stack.append((tag,hidden,suppressed,main,capture))

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        for frame in reversed(self.stack):
            if frame[4] is not None:
                frame[4].append(data)
                break
        if not self.stack:
            return
        tag,hidden,suppressed,main,_=self.stack[-1]
        if not hidden and not suppressed and tag != "title" and data.strip():
            self.body_words.append(data)
            if main:
                self.main_words.append(data)


def page_family(route):
    p = route.split("/")
    if len(p) >= 6 and p[0]=="states" and p[2]=="cities":
        return "city service category" if p[4]=="services" and len(p)>6 else "city "+p[4]
    if p[0]=="colleges" and len(p)>=4:
        return "college profile"
    if p[0]=="states" and len(p)>=3:
        return "state hub" if len(p)==3 else "state "+p[2]
    if p[0]=="school-commons" and len(p)>2:
        return "School Commons project"
    if p[0]=="guides":
        return "guide"
    return "other"


def normalized_opening(text, route):
    s=text.casefold()
    parts=route.split("/")
    labels=[]
    if len(parts)>5 and parts[0]=="states" and parts[2]=="cities":
        labels=[parts[3],parts[1]]
    elif parts[0] in ("states","colleges") and len(parts)>2:
        labels=[p for p in parts[1:-1] if p not in ("services","k12","college")]
    for label in sorted(labels,key=len,reverse=True):
        term=label.replace("-"," ")
        s=re.sub(r"\b"+re.escape(term)+r"\b","{place}",s)
    return clean(re.sub(r"\b\d[\d,.]*\b","{n}",s))


class CrawlRules:
    def __init__(self,text):
        self.groups=[]
        self.sitemaps=[]
        agents=[]
        directives=[]
        for line in text.splitlines():
            line=line.partition("#")[0].strip()
            if ":" not in line:
                continue
            key,value=(part.strip() for part in line.split(":",1))
            key=key.lower()
            if key=="user-agent":
                if directives:
                    self.groups.append((agents,directives))
                    agents,directives=[],[]
                agents.append(value.lower())
            elif key in {"allow","disallow"} and agents:
                directives.append((key,value))
            elif key=="sitemap":
                self.sitemaps.append(value)
        if agents:
            self.groups.append((agents,directives))

    @lru_cache(maxsize=4)
    def for_agent(self,agent):
        candidates=[]
        for names,directives in self.groups:
            lengths=[0 if n=="*" else len(n) for n in names if n=="*" or n in agent.lower()]
            if lengths:
                candidates.append((max(lengths),directives))
        best=max((length for length,_ in candidates),default=-1)
        rules=[]
        for length,directives in candidates:
            if length!=best:
                continue
            for kind,pat in directives:
                if not pat: continue
                final=pat.endswith("$")
                escaped=re.escape(pat[:-1] if final else pat).replace(r"\*",".*")
                rules.append((len(pat.strip("*$")),kind=="allow",re.compile("^"+escaped+("$" if final else ""))))
        return rules

    def allowed(self,agent,path):
        matched=[(length,allow) for length,allow,pattern in self.for_agent(agent) if pattern.search(path)]
        return max(matched,default=(0,True))[1]


class Reporter:
    def __init__(self,output):
        self.output=output
        self.counts=Counter()
        self.severities={}
        self.examples=defaultdict(list)
        self.file=gzip.open(output/"findings.csv.gz","wt",encoding="utf-8",newline="")
        self.writer=csv.writer(self.file)
        self.writer.writerow(("severity","check","page","detail"))

    def add(self,severity,check,route,detail=""):
        self.counts[check]+=1
        self.severities[check]=severity
        if len(self.examples[check])<5:
            self.examples[check].append({"page":route,"detail":detail[:350]})
        self.writer.writerow((severity,check,route,detail))

    def close(self):
        self.file.close()


def load_sitemap(site, files, rep):
    destinations=set()
    stack=["sitemap.xml"]
    visited=set()
    while stack:
        path=stack.pop()
        if path in visited:
            rep.add("error","recursive_or_duplicate_sitemap",path)
            continue
        visited.add(path)
        try:
            xml=ET.parse(site/path).getroot()
        except (OSError,ET.ParseError) as e:
            rep.add("error","unreadable_sitemap",path,str(e))
            continue
        if xml.tag not in {NS+"sitemapindex",NS+"urlset"}:
            rep.add("error","invalid_sitemap_root",path,xml.tag)
            continue
        if not 0 < len(xml) <= 50000 or (site/path).stat().st_size>52428800:
            rep.add("error","invalid_sitemap_size",path,str(len(xml)))
        for element in xml:
            url=element.findtext(NS+"loc","")
            try:
                dest=local_path(url)
            except ValueError:
                rep.add("error","invalid_sitemap_url",path,url)
                continue
            if xml.tag==NS+"sitemapindex":
                stack.append(dest)
                continue
            if dest in destinations: rep.add("error","repeated_sitemap_destination",path,url)
            if dest not in files: rep.add("error","missing_sitemap_destination",path,url)
            destinations.add(dest)
    return destinations,len(visited)


def source_inventory(site):
    urls=set()
    for p in (site/"content").glob("*-local.json"):
        data=json.loads(p.read_text())
        for key,row in data.items():
            if not isinstance(row,dict):
                continue
            if row.get("source_url"):
                urls.add(row["source_url"])
            for note in row.get("additional_answers", []):
                if note.get("source_url"):
                    urls.add(note["source_url"])
            if p.name == "college-profiles-local.json" and row.get("status") == "complete":
                if isinstance(row["sections"], list):
                    urls.update(item["source_url"] for item in row["sections"])
                else:
                    urls.update(url for label, url in row["sources"])
    registry=site/"content/school-commons.json"
    if registry.exists():
        for row in json.loads(registry.read_text()).get("activities",[]):
            if row.get("status")=="approved" and row.get("source_url"):
                urls.add(row["source_url"])
    return urls


@lru_cache(maxsize=32768)
def absolute_target(url):
    parts=urlsplit(url)
    if parts.netloc.lower()!=DOMAIN:
        return None
    path=unquote(parts.path or "/")
    name=posixpath.normpath(path).lstrip("/")
    if name==".":name=""
    return name+("/" if name else "")+"index.html" if path.endswith("/") else name


def has_known_source(url,known):
    if url in known: return True
    host=(urlsplit(url).hostname or "").lower()
    return host.endswith((".gov",".edu")) or bool(re.search(r"\.k12\.[a-z]{2}\.us$",host))


def analyze_schema(doc,visible,route,rep):
    types=set()
    for raw in doc.schemas:
        try:
            data=json.loads("".join(raw))
        except (json.JSONDecodeError,RecursionError) as e:
            rep.add("error","malformed_json_ld",route,str(e))
            continue
        if not isinstance(data,(dict,list)):
            rep.add("error","invalid_json_ld_root",route)
            continue
        found=False
        for item in flatten(data):
            kind=item.get("@type",[])
            if isinstance(kind,str): kind=[kind]
            if not isinstance(kind,list):
                continue
            recognized=[x for x in kind if isinstance(x,str)]
            types.update(recognized)
            found|=bool(recognized)
            if "FAQPage" in recognized:
                entities=item.get("mainEntity",[])
                for question in entities if isinstance(entities,list) else [entities]:
                    if not isinstance(question,dict):
                        continue
                    answer=question.get("acceptedAnswer",{})
                    if not isinstance(answer,dict):
                        continue
                    for value in [question.get("name"),answer.get("text")]:
                        if isinstance(value,str) and value.strip():
                            plain=clean(re.sub("<[^>]+>"," ",value)).casefold()
                            if plain and plain not in visible:
                                rep.add("warning","faq_markup_text_not_found",route,plain[:180])
        if not found:rep.add("warning","untyped_json_ld",route)
    return types


def inspect_page(site,route,files,pages,sitemap,rules,known,reachable,rep,db,fragments,indicators):
    doc=Document()
    try:
        doc.feed((site/route).read_text(encoding="utf-8"))
        doc.close()
    except (OSError,UnicodeError,ValueError) as e:
        rep.add("error","unreadable_html",route,str(e))
        return []
    family=page_family(route)
    page_url=BASE+display(route)
    base=urljoin(page_url,doc.base) if doc.base else page_url
    titles=[clean("".join(t)) for t in doc.titles]
    viewports = doc.metas["viewport"]
    if len(viewports) != 1 or not re.search(r"\bwidth\s*=\s*device-width\b", viewports[0], re.I):
        rep.add("warning","mobile_viewport_missing_or_conflicting",route,str(viewports))
    for viewport in viewports:
        if re.search(r"user-scalable\s*=\s*(?:no|0)\b|maximum-scale\s*=\s*1(?:\.0+)?(?:\s*[,;]|$)", viewport, re.I):
            rep.add("warning","mobile_zoom_restricted",route,viewport)
    descriptions=doc.metas["description"]
    directives={name:{word for content in doc.metas[name] for word in re.split(r"[,\s]+",content.lower())} for name in ("robots","googlebot","oai-searchbot")}
    noindex=bool((directives["robots"]|directives["googlebot"]) & {"noindex","none"})
    indexable=not noindex
    indicators["html_pages"]+=1
    indicators["indexable_html_pages" if indexable else "noindex_html_pages"]+=1
    if reachable:
        indicators["reachable_html_pages"]+=1
    elif indexable:
        rep.add("warning","indexable_unreachable_from_home",route)
    if route in sitemap and noindex:
        rep.add("error","noindex_url_in_sitemap",route)
    elif indexable and route not in sitemap:
        rep.add("warning","indexable_url_missing_from_sitemap",route)
    if not rules.allowed("Googlebot",urlsplit(page_url).path):
        indicators["googlebot_disallowed_pages"]+=1
        if route in sitemap:rep.add("error","sitemap_url_blocked_for_google",route)
    if not rules.allowed("OAI-SearchBot",urlsplit(page_url).path):
        indicators["oai_searchbot_disallowed_pages"]+=1
        if route in sitemap:rep.add("review","sitemap_url_blocked_for_oai_search",route)
    if not doc.lang:
        rep.add("warning","missing_html_language",route)
    if len(titles)!=1 or not titles[0]:
        rep.add("error","missing_or_multiple_titles",route,str(titles))
    if indexable and (len(descriptions)!=1 or not descriptions[0].strip()):
        rep.add("warning","missing_or_multiple_descriptions",route,str(descriptions))
    if len(doc.canonicals)!=1:
        rep.add("error" if indexable else "review","canonical_count_"+("indexable" if indexable else "noindex"),route,str(doc.canonicals))
    else:
        try:
            canonical=local_path(doc.canonicals[0])
        except ValueError:
            rep.add("error","invalid_or_external_canonical",route,doc.canonicals[0])
        else:
            if canonical not in files:rep.add("error","canonical_destination_absent",route,canonical)
            elif canonical!=route:
                rep.add("error" if route in sitemap else "review","sitemap_canonical_mismatch" if route in sitemap else "alternate_canonical",route,canonical)
    for key in sorted(doc.anchors_repeated):
        rep.add("warning","duplicate_html_id",route,key)

    visible=clean(" ".join(doc.main_words if doc.has_main else doc.body_words))
    blocks=[(tag,clean("".join(raw))) for tag,raw,inmain in doc.blocks if (inmain or not doc.has_main) and clean("".join(raw))]
    heading_count=sum(tag=="h1" and bool(clean("".join(raw))) for tag,raw,_ in doc.blocks)
    if heading_count!=1:rep.add("warning","visible_h1_count",route,str(heading_count))
    previous=0
    for tag,value in blocks:
        if tag.startswith("h"):
            level=int(tag[1])
            if previous and level>previous+1:
                rep.add("review","heading_level_jump",route,tag+" "+value[:180])
                break
            previous=level
    h1_index=next((i for i,(tag,_) in enumerate(blocks) if tag=="h1"),-1)
    following=blocks[h1_index+1:]
    ps=[value for tag,value in following[:6] if tag=="p" and len(WORD.findall(value))>=8]
    lead=ps[0] if ps else ""
    has_qa=False
    for i,(tag,heading) in enumerate(blocks):
        if tag=="p" or not ("?" in heading or QUESTION.search(heading)):continue
        for next_tag,answer in blocks[i+1:i+4]:
            if next_tag.startswith("h"):break
            if next_tag=="p" and len(WORD.findall(answer))>=5:
                has_qa=True
                break
        if has_qa:break
    structured=analyze_schema(doc,visible.casefold(),route,rep)
    if indexable:
        if lead:indicators["indexable_with_early_paragraph"]+=1
        else:rep.add("review","indexable_without_early_explanatory_paragraph",route)
        if has_qa:indicators["indexable_with_visible_question_answer"]+=1
        if structured:indicators["indexable_with_typed_json_ld"]+=1
        else:rep.add("review","indexable_without_typed_json_ld",route)
        if not doc.has_main:rep.add("review","indexable_without_main_landmark",route)

    outgoing=set()
    seen_links=set()
    for src in doc.assets:
        try:
            target = urljoin(base,src)
            if urlsplit(target).scheme not in {"http","https"}:
                continue
            asset = absolute_target(target)
            if asset is not None and asset not in files:
                rep.add("error","missing_internal_page_asset",route,src)
        except ValueError:
            rep.add("warning","malformed_asset_url",route,src)
    if doc.image_alt_missing:
        rep.add("warning","visible_images_missing_alt_attribute",route,str(doc.image_alt_missing))
    cited=False
    main_cited=False
    externals=set()
    for raw,incontent,inmain in doc.links:
        if (raw,incontent,inmain) in seen_links:continue
        seen_links.add((raw,incontent,inmain))
        try:
            target=urljoin(base,raw)
            parts=urlsplit(target)
            if parts.scheme not in ("https","http"):continue
            dest=absolute_target(target)
            if dest is None:
                if incontent:
                    externals.add(parts.hostname)
                    if has_known_source(target,known):
                        cited=True
                        if inmain or not doc.has_main:
                            main_cited=True
                continue
        except ValueError:
            rep.add("warning","malformed_link",route,raw)
            continue
        if dest not in files:
            folder_index=dest.rstrip("/")+"/index.html"
            if folder_index in files:
                dest=folder_index
            else:
                rep.add("error","broken_internal_link",route,raw)
                continue
        if dest in pages:
            outgoing.add(dest)
            fragment=unquote(parts.fragment)
            if fragment and not fragment.startswith(":~:text="):
                fragment=fragment.split(":~:text=",1)[0]
                if fragment:
                    if dest==route:
                        if fragment not in doc.ids and fragment.lower()!="top":rep.add("warning","missing_link_fragment",route,raw)
                    else:
                        fragments[dest].setdefault(fragment,route)
    if indexable:
        if externals:indicators["indexable_with_external_content_link"]+=1
        if cited:indicators["indexable_with_recognized_source_link"]+=1
        if main_cited:indicators["indexable_with_recognized_source_in_main"]+=1
        elif family in {"city k12","city colleges","college profile","guide","School Commons project","state hub"}:
            rep.add("review","no_recognized_source_in_main_content",route,family)
    db.execute("insert into page values(?,?,?,?,?,?,?,?,?,?,?)",(
        route,family,indexable,reachable,bool(lead),has_qa,cited,
        digest(clean(titles[0]).casefold()) if titles else None,
        digest(clean(descriptions[0]).casefold()) if descriptions else None,
        digest(visible.casefold()) if len(WORD.findall(visible))>=30 else None,
        digest(normalized_opening(lead,route)) if len(WORD.findall(lead))>=12 else None))
    return outgoing


def duplicate_report(db,output,rep):
    columns={"title_hash":"duplicate_title","description_hash":"duplicate_description",
             "body_hash":"duplicate_visible_body","opening_hash":"repeated_normalized_opening"}
    with gzip.open(output/"duplicate-groups.csv.gz","wt",encoding="utf-8",newline="") as handle:
        writer=csv.writer(handle)
        writer.writerow(("rule","group_id","indexable_pages_in_group","route"))
        for col,rule in columns.items():
            # Partition by family for normalized openings, where legitimate shared formats are common.
            partition=("family," if col=="opening_hash" else "")+col
            threshold=5 if col=="opening_hash" else 2
            sql=(f"select route,{col},n from (select route,{col},"
                 f"count(*) over(partition by {partition}) n from page where indexable=1 and {col} is not null) "
                 "where n>=? order by n desc,2,route")
            for route,group,n in db.execute(sql,(threshold,)):
                writer.writerow((rule,group,n,route))
                rep.add("review" if col=="opening_hash" else "warning",rule,route,f"{n} pages in group {group[:16]}")


def run(site,output,phase,baseline,artifact):
    if output.resolve().is_relative_to(site.resolve()):
        raise ValueError("Place the audit output outside the site to keep reports out of the crawl")
    if not site.is_dir():raise ValueError(f"Site tree does not exist: {site}")
    output.mkdir(parents=True,exist_ok=True)
    rep=Reporter(output)
    files=set()
    for parent,dirs,names in os.walk(site):
        dirs[:]=[d for d in dirs if not d.startswith(".") and d!="node_modules"]
        prefix=Path(parent).relative_to(site)
        files.update((prefix/n).as_posix() for n in names if not n.startswith("."))
    pages={f for f in files if f.lower().endswith((".html",".htm"))}
    if not pages:
        rep.close()
        raise ValueError("No rendered HTML files found")
    robots_path=site/"robots.txt"
    if not robots_path.exists():rep.add("warning","robots_file_missing","robots.txt")
    rules=CrawlRules(robots_path.read_text(encoding="utf-8") if robots_path.exists() else "")
    if BASE+"/sitemap.xml" not in rules.sitemaps:rep.add("warning","root_sitemap_not_declared_in_robots","robots.txt")
    sitemap,map_count=load_sitemap(site,files,rep)
    known=source_inventory(site)
    indicators=Counter()
    fragments=defaultdict(dict)
    seen=set()
    todo=deque()
    if "index.html" in pages:
        seen.add("index.html");todo.append("index.html")
    else:
        rep.add("error","home_page_missing","index.html")
    with tempfile.TemporaryDirectory(prefix="school-seo-") as tmp:
        db=sqlite3.connect(str(Path(tmp)/"audit.sqlite"))
        db.execute("pragma journal_mode=off")
        db.execute("pragma synchronous=off")
        db.execute("create table page(route text,family text,indexable int,reachable int,lead int,qa int,source int,title_hash text,description_hash text,body_hash text,opening_hash text)")
        while todo:
            route=todo.popleft()
            children=inspect_page(site,route,files,pages,sitemap,rules,known,True,rep,db,fragments,indicators)
            for dest in children:
                if dest not in seen:seen.add(dest);todo.append(dest)
            if indicators["html_pages"] % 25000 == 0: print(f"Inspected {indicators['html_pages']:,} pages",flush=True)
        for route in sorted(pages-seen):
            inspect_page(site,route,files,pages,sitemap,rules,known,False,rep,db,fragments,indicators)
            if indicators["html_pages"] % 25000 == 0: print(f"Inspected {indicators['html_pages']:,} pages",flush=True)
        for dest,requested in fragments.items():
            page=Document()
            try:
                page.feed((site/dest).read_text(encoding="utf-8"));page.close()
            except (OSError,UnicodeError,ValueError):
                continue
            for fragment,origin in requested.items():
                if fragment not in page.ids and fragment.lower()!="top":rep.add("warning","missing_link_fragment",origin,display(dest)+"#"+fragment)
        duplicate_report(db,output,rep)
        families={}
        for family,n,idx,reachable,leads,qa,src in db.execute("select family,count(*),sum(indexable),sum(reachable),sum(indexable*lead),sum(indexable*qa),sum(indexable*source) from page group by family order by family"):
            families[family]={"pages":n,"indexable":idx,"reachable_from_home":reachable,"indexable_with_early_paragraph":leads,"indexable_with_question_answer":qa,"indexable_with_source":src}
        db.close()
    rep.close()
    report={"format_version":1,"phase":phase,"artifact":artifact,"indicators":dict(indicators),
            "sitemap_files":map_count,"sitemap_destinations":len(sitemap),"page_types":families,
            "checks":{k:{"severity":rep.severities[k],"count":rep.counts[k],"examples":rep.examples[k]} for k in sorted(rep.counts)},
            "method_limits":CAVEATS}
    if baseline:
        old=json.loads(baseline.read_text(encoding="utf-8"))
        if old.get("format_version")!=1:raise ValueError("Baseline uses an incompatible audit format")
        comparison={}
        for key in sorted(old["checks"].keys()|report["checks"].keys()):
            before=old["checks"].get(key,{}).get("count",0)
            after=rep.counts.get(key,0)
            comparison[key]={"baseline":before,"current":after,"delta":after-before}
        report["comparison"]={"baseline_artifact":old.get("artifact"),"baseline_html_pages":old["indicators"]["html_pages"],"checks":comparison}
    (output/"summary.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    total=indicators["html_pages"];idx=indicators["indexable_html_pages"]
    lines=[f"## Schools In My City {phase} crawl","",f"Rendered pages inspected: **{total:,}**. Indexable by static meta directives: **{idx:,}**. Reachable from home through HTML links: **{indicators['reachable_html_pages']:,}**.","",
           f"Sitemap destinations: {len(sitemap):,}. Indexable pages with an early explanatory paragraph: {indicators['indexable_with_early_paragraph']:,}. Indexable pages with an identified source: {indicators['indexable_with_recognized_source_link']:,}.","",
           "| Severity | Check | Occurrences |","|---|---|---:|"]
    for key,count in sorted(rep.counts.items(),key=lambda k:({"error":0,"warning":1,"review":2}[rep.severities[k[0]]],-k[1],k[0])):
        lines.append(f"| {rep.severities[key]} | {key.replace('_',' ')} | {count:,} |")
    lines.extend(["","Open findings.csv.gz for page-level detail and duplicate-groups.csv.gz for all group members.","","### Interpretation","",*["- "+v for v in CAVEATS]])
    (output/"summary.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(f"{phase} crawl complete: {total:,} HTML pages, {len(sitemap):,} sitemap destinations, {sum(rep.counts.values()):,} findings.")
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--phase",choices=("baseline","final"),default="baseline")
    parser.add_argument("--baseline-summary",type=Path)
    parser.add_argument("--artifact",default="local static site")
    parser.add_argument("--fail-on-errors",action="store_true")
    a=parser.parse_args()
    result=run(a.site,a.output,a.phase,a.baseline_summary,a.artifact)
    if a.fail_on_errors and any(v["severity"]=="error" for v in result["checks"].values()):
        sys.exit(1)
