"""Display current operating-status evidence alongside dated directory records."""
from html import escape
import json
import re
from urllib.parse import urlsplit


STATUS_LABELS = {
    "closed": "Closed",
    "closure_announced": "Closure announced",
    "merged": "Merged into another institution",
    "degree_programs_ended": "Degree programs ended",
    "system_administrative_office": "System administrative office",
    "pending_successor_id": "Successor school under review",
}


def attach_status_reviews(records, path, identifier):
    if not path.is_file():
        return
    reviews = json.loads(path.read_text(encoding="utf-8"))
    for record in records:
        key = identifier(record)
        if key in reviews:
            review = reviews.pop(key)
            if review["name"] != record["name"] or review["status"] not in STATUS_LABELS:
                raise ValueError(f"{path}: invalid status or name for {key}")
            record["status_review"] = review
    if reviews:
        raise ValueError(f"{path}: unknown status review IDs: {sorted(reviews)}")


def status_label(review):
    label = STATUS_LABELS[review["status"]]
    if year := review.get("effective_school_year"):
        label += " (" + year + ")"
    return label


def status_section(review, heading):
    links = []
    for index, source in enumerate(review["source_urls"], start=1):
        url = urlsplit(source)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError(f"Invalid status source for {review['name']}")
        label = "Official status source"
        if len(review["source_urls"]) > 1:
            label += f" {index}"
        label += " (" + url.hostname.removeprefix("www.") + ")"
        links.append(f'<a href="{escape(source)}">{escape(label)}</a>')
    return (f'<section class="directory-status"><{heading}>{escape(status_label(review))}</{heading}>'
            f'<p>{escape(review["reason"])}</p><p>{" · ".join(links)}</p></section>')


def verify_status_updates(site, school_pages, colleges):
    """Check the staged content within each reviewed record's actual page or school card."""
    for route, records in school_pages:
        reviewed = [r for r in records if r.get("status_review")]
        if not reviewed:
            continue
        content = (site / route.strip("/") / "index.html").read_text(encoding="utf-8")
        for row in reviewed:
            anchor = f'school-{row["sector"].lower()}-{row["id"]}'
            card = re.search(r'<li\b[^>]*\sid="' + re.escape(anchor) + r'"[^>]*>(.*?)</li>', content, re.S)
            if not card or status_section(row["status_review"], "h4") not in card[1]:
                raise ValueError(f"Missing status update or citation: {route}#{anchor}")
    for college in colleges:
        if review := college.get("status_review"):
            content = (site / college["path"]).read_text(encoding="utf-8")
            main = re.search(r"<main\b[^>]*>(.*?)</main>", content, re.I | re.S)
            if not main or status_section(review, "h2") not in main[1]:
                raise ValueError(f'Missing college status update or citation: {college["path"]}')
