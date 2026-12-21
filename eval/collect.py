# ruff: noqa: E501  (report tables and headers read better on one line)
"""Collect real job descriptions for the evaluation set.

Reads the public job APIs of watchlist companies (Greenhouse, Ashby, Personio,
SmartRecruiters), keeps postings that match data/targets.yaml, and saves the full text
of a varied sample to eval/jds/<id>.md. These are company feeds, never job boards.

    jp_env\\Scripts\\python eval\\collect.py --count 10
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

import httpx
from sqlmodel import Session, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import get_engine  # noqa: E402
from app.models import AtsKind, WatchlistCompany  # noqa: E402
from app.watchlist.feeds import _greenhouse_board  # noqa: E402
from app.watchlist.targets import load_targets  # noqa: E402

JDS = ROOT / "eval" / "jds"
UA = {"User-Agent": "Mozilla/5.0 (compatible; JobPilot/0.1; personal evaluation set)"}
MIN_CHARS = 1200


@dataclass
class Candidate:
    company: str
    title: str
    location: str | None
    url: str
    text: str


def html_to_text(raw: str) -> str:
    text = html.unescape(raw)
    text = re.sub(r"(?i)<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def greenhouse(client: httpx.Client, company: str, url: str) -> list[Candidate]:
    board = _greenhouse_board(url)
    host = "boards-api.eu.greenhouse.io" if ".eu." in url else "boards-api.greenhouse.io"
    data = client.get(f"https://{host}/v1/boards/{board}/jobs", params={"content": "true"}).json()
    return [
        Candidate(
            company,
            j["title"],
            (j.get("location") or {}).get("name"),
            j["absolute_url"],
            html_to_text(j.get("content") or ""),
        )
        for j in data.get("jobs", [])
    ]


def ashby(client: httpx.Client, company: str, url: str) -> list[Candidate]:
    board = url.rstrip("/").split("/")[3]
    data = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}").json()
    return [
        Candidate(
            company,
            j["title"],
            j.get("location"),
            j["jobUrl"],
            j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml") or ""),
        )
        for j in data.get("jobs", [])
        if j.get("isListed", True)
    ]


def personio(client: httpx.Client, company: str, url: str) -> list[Candidate]:
    host = httpx.URL(url).host
    root = ElementTree.fromstring(client.get(f"https://{host}/xml").content)
    out = []
    for p in root.iter("position"):
        parts = [
            f"{d.findtext('name') or ''}\n{html_to_text(d.findtext('value') or '')}"
            for d in p.iter("jobDescription")
        ]
        out.append(
            Candidate(
                company,
                (p.findtext("name") or "").strip(),
                p.findtext("office"),
                f"https://{host}/job/{p.findtext('id')}",
                "\n\n".join(parts),
            )
        )
    return out


def smartrecruiters(client: httpx.Client, company: str, url: str) -> list[Candidate]:
    cid = url.rstrip("/").split("/")[3]
    api = f"https://api.smartrecruiters.com/v1/companies/{cid}/postings"
    listing = client.get(api, params={"limit": 100, "country": "de"}).json()
    out = []
    targets = load_targets()
    for item in listing.get("content", []):
        loc = item.get("location") or {}
        where = ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
        if not targets.job(item["name"], where).ok:
            continue  # only fetch details for matches
        time.sleep(0.5)
        detail = client.get(f"{api}/{item['id']}").json()
        sections = (detail.get("jobAd") or {}).get("sections") or {}
        text = "\n\n".join(
            f"{s.get('title', '')}\n{html_to_text(s.get('text') or '')}"
            for s in sections.values()
            if isinstance(s, dict)
        )
        out.append(
            Candidate(
                company,
                item["name"],
                where,
                f"https://jobs.smartrecruiters.com/{cid}/{item['id']}",
                text,
            )
        )
    return out


READERS = {
    AtsKind.GREENHOUSE: greenhouse,
    AtsKind.ASHBY: ashby,
    AtsKind.PERSONIO: personio,
    AtsKind.SMARTRECRUITERS: smartrecruiters,
}


def looks_german(text: str) -> bool:
    words = re.findall(r"\b(und|wir|die|der|für|mit|Sie|Ihre|deine|bei)\b", text)
    return len(words) > 25


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--german", type=int, default=3, help="aim for this many German JDs")
    args = parser.parse_args()

    targets = load_targets()
    with Session(get_engine()) as session:
        companies = session.exec(
            select(WatchlistCompany).where(WatchlistCompany.ats.in_(list(READERS)))  # type: ignore[attr-defined]
        ).all()
    found: list[Candidate] = []
    with httpx.Client(timeout=30, headers=UA, follow_redirects=True) as client:
        for c in sorted(companies, key=lambda c: c.company):
            assert c.careers_url
            try:
                posts = READERS[c.ats](client, c.company, c.careers_url)
            except Exception as exc:  # one broken feed must not stop the collection
                print(f"  {c.company}: {type(exc).__name__} {exc}"[:120])
                continue
            hits = [
                p for p in posts if targets.job(p.title, p.location).ok and len(p.text) >= MIN_CHARS
            ]
            print(f"{c.company}: {len(posts)} postings, {len(hits)} match")
            found += hits

    # Drop near-duplicates (the same posting for two teams), then take a varied sample:
    # German ones first (at most two per company), one per company, then the rest.
    def words(title: str) -> set[str]:
        return {w for w in re.findall(r"\w{3,}", title.lower()) if w not in {"der", "die", "und"}}

    unique: list[Candidate] = []
    for p in found:
        same = (
            q
            for q in unique
            if q.company == p.company
            and len(words(p.title) & words(q.title)) / max(1, len(words(p.title) | words(q.title)))
            > 0.6
        )
        if next(same, None) is None:
            unique.append(p)
    found = unique
    german: list[Candidate] = []
    for p in found:
        if looks_german(p.text) and sum(g.company == p.company for g in german) < 2:
            german.append(p)
    german = german[: args.german]
    picked: list[Candidate] = list(german)
    seen = {p.company for p in picked}
    for p in found:
        if len(picked) >= args.count:
            break
        if p not in picked and p.company not in seen:
            picked.append(p)
            seen.add(p.company)
    for p in found:
        if len(picked) >= args.count:
            break
        if p not in picked:
            picked.append(p)

    JDS.mkdir(parents=True, exist_ok=True)
    for i, p in enumerate(picked, 1):
        name = f"{i:02d}-{slug(p.company)}-{slug(p.title)}"
        header = (
            f"<!-- source: {p.url}\n     company: {p.company}\n     title: {p.title}\n"
            f"     location: {p.location or ''}\n     collected: {time.strftime('%Y-%m-%d')} -->\n\n"
        )
        (JDS / f"{name}.md").write_text(header + p.text + "\n", encoding="utf-8")
        print("saved", name, "(DE)" if looks_german(p.text) else "(EN)")


if __name__ == "__main__":
    main()
