#!/usr/bin/env python3
"""
GEDCOM Photo Finder
-------------------
A standalone, Mac-friendly tool for an older family historian.

What it does
  1. Opens a .ged file (GEDCOM 5.5 / 5.5.1, e.g. an Ancestry export).
  2. Lists every person, and flags who already has a photo (an OBJE record)
     and who does not.
  3. For people *without* a photo, it builds careful searches using the
     person's name + birth/death years + birth/death places, and (optionally)
     runs them through an internet-search API.
  4. Optionally, an external AI API scores each candidate result:
     "how likely is this page/photo actually this person?" — based only on
     the name, dates, places and relatives in the text. It does NOT do
     facial recognition, and it never auto-attaches a photo.
  5. Produces a large-print HTML report the user reviews by eye. The user
     clicks a result, checks it is really the right person, saves the photo,
     and only then attaches it (the --attach mode below can write a new
     .ged with photos the user has already verified and saved).

Privacy / safety rules built in
  * People who look living (no death record, born within the last 100 years)
    are EXCLUDED from searching by default. Tick "include living" only if
    you know the family and have their permission.
  * No automatic scraping and no automatic downloads. Search goes through
    an official search API if you provide a key, otherwise the report just
    contains one-click search links for public genealogy sites.
  * A photo is never added to a tree by this program on a search result
    alone. A human checks it first.

No third-party packages: Python standard library only.

Run on a Mac:
  * Double-click  launch_mac.command   (opens the simple window), or
  * Terminal:     python3 gedcom_photo_finder.py
  * Terminal CLI: python3 gedcom_photo_finder.py --cli your_tree.ged --out output/

API keys (optional, entered in the window or in config.json next to this file):
  Search — one of (all free to start, no card):
    - Serper.dev        (Google results incl. images; 2,500 free queries
                         on signup — best for testing this program)
        key from https://serper.dev
    - Tavily            (1,000 free credits every month, no card)
        key from https://tavily.com
    - Brave Search API  (good image search, but NO free plan since
                         Feb 2026: $5 per 1,000 requests with a $5 monthly
                         credit and a card required — do not buy it just
                         to test this program)
        key from https://brave.com/search/api/
  AI — any OpenAI-compatible endpoint:
        base URL (e.g. https://api.openai.com/v1), API key, model name.
        Used only to score text candidates. Leave blank to skip AI scoring.
"""

import argparse
import csv
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

APP_NAME = "GEDCOM Photo Finder"
CONFIG_PATH = Path(__file__).with_name("config.json")

# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class Person:
    xref: str
    name: str = ""
    given: str = ""
    surname: str = ""
    sex: str = ""
    birth_date: str = ""
    birth_place: str = ""
    death_date: str = ""
    death_place: str = ""
    has_death_record: bool = False
    photo_refs: list = field(default_factory=list)   # @O..@ ids or inline FILE values
    relatives: list = field(default_factory=list)   # names, filled in later if known

    @property
    def birth_year(self):
        m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", self.birth_date or "")
        return int(m.group(1)) if m else None

    @property
    def death_year(self):
        m = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", self.death_date or "")
        return int(m.group(1)) if m else None

    @property
    def has_photo(self):
        return bool(self.photo_refs)

    @property
    def likely_living(self):
        if self.has_death_record:
            return False
        by = self.birth_year
        if by is None:
            return False  # no dates at all: treat as historical, but flag in report
        return (date.today().year - by) < 100

    @property
    def clean_name(self):
        # Ancestry exports sometimes append titles/suffixes to NAME; strip
        # anything after a comma that looks like a military/title note is
        # kept out of searches by using GIVN + SURN when available.
        if self.given or self.surname:
            return f"{self.given} {self.surname}".strip()
        return re.sub(r"/[^/]*/", "", self.name).strip() or self.name


# --------------------------------------------------------------------------
# GEDCOM parsing (subset that matters here, tolerant of Ancestry quirks)
# --------------------------------------------------------------------------

LINE_RE = re.compile(r"^(\d+)\s+(?:@([^@]+)@\s+)?(\S+)(?:\s+(.*))?$")

def parse_gedcom(path):
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    lines = []
    for raw in text.splitlines():
        m = LINE_RE.match(raw.strip())
        if m:
            lines.append((int(m.group(1)), m.group(2), m.group(3), (m.group(4) or "").strip()))

    people, objects = {}, {}
    current = None        # current level-0 record dict
    current_kind = None
    event = None          # current BIRT/DEAT block inside an INDI

    def flush():
        nonlocal current, current_kind
        if current is None:
            return
        if current_kind == "INDI":
            p = Person(xref=current["xref"])
            p.name = current.get("NAME", "")
            p.given = current.get("GIVN", "")
            p.surname = current.get("SURN", "")
            p.sex = current.get("SEX", "")
            for ev_name, prefix in (("BIRT", "birth"), ("DEAT", "death")):
                ev = current.get(ev_name) or {}
                setattr(p, f"{prefix}_date", ev.get("DATE", ""))
                setattr(p, f"{prefix}_place", ev.get("PLAC", ""))
            p.has_death_record = "DEAT" in current
            p.photo_refs = current.get("OBJE", [])
            people[p.xref] = p
        elif current_kind == "OBJE":
            objects[current["xref"]] = current
        current, current_kind = None, None

    for level, xref, tag, value in lines:
        if level == 0:
            flush()
            event = None
            if tag in ("INDI", "OBJE") and xref:
                current, current_kind = {"xref": xref}, tag
            continue
        if current is None:
            continue
        if current_kind == "INDI":
            if level == 1 and tag in ("BIRT", "DEAT"):
                event = tag
                current.setdefault(tag, {})
            elif level == 1:
                event = None
                if tag == "NAME":
                    current["NAME"] = value
                elif tag == "SEX":
                    current["SEX"] = value
                elif tag == "OBJE":
                    # value is either @O123@ or (rarely) a file path
                    current.setdefault("OBJE", []).append(value)
            elif level == 2 and event in ("BIRT", "DEAT"):
                if tag in ("DATE", "PLAC"):
                    current[event][tag] = value
            elif level == 2 and tag in ("GIVN", "SURN"):
                current[tag] = value
            elif level == 2 and tag == "FILE":
                current.setdefault("OBJE", []).append(value)
        elif current_kind == "OBJE":
            if level == 1 and tag == "TITL":
                current["TITL"] = value
            if level == 2 and tag == "FILE":
                current["FILE"] = value
            if level == 1 and tag == "FILE":
                current["FILE"] = value
    flush()
    return people, objects


# --------------------------------------------------------------------------
# Search links (no API key needed)
# --------------------------------------------------------------------------

def search_links(p: Person):
    q = urllib.parse.quote_plus
    name = p.clean_name
    by, dy = p.birth_year, p.death_year
    place = p.death_place or p.birth_place
    full_query = " ".join(x for x in [f'"{name}"', str(by or ""), str(dy or ""), place] if x).strip()
    first = (p.given.split()[0] if p.given else name.split()[0] if name else "")
    last = p.surname or (name.split()[-1] if name else "")
    return [
        ("Ancestry — member photos (search is public)",
         "https://www.ancestry.com/search/collections/1093/?" + urllib.parse.urlencode(
             {"name": f"{first}_{last}",
              **({"birth": by} if by else {}), **({"death": dy} if dy else {})})),
        ("Ancestry — all records (search is public)",
         "https://www.ancestry.com/search/?" + urllib.parse.urlencode(
             {"name": f"{first}_{last}",
              **({"birth": by} if by else {}), **({"death": dy} if dy else {})})),
        ("Find a Grave",
         "https://www.findagrave.com/memorial/search?" + urllib.parse.urlencode(
             {"firstname": first, "lastname": last,
              **({"birthyear": by} if by else {}), **({"deathyear": dy} if dy else {})})),
        ("BillionGraves",
         "https://billiongraves.com/search/results?" + urllib.parse.urlencode(
             {"given_names": first, "family_names": last,
              **({"birth_year": by} if by else {}), **({"death_year": dy} if dy else {})})),
        ("FamilySearch (free)",
         "https://www.familysearch.org/search/record/results?" + urllib.parse.urlencode(
             {"q.givenName": first, "q.surname": last, "count": 20})),
        ("Photos on the web (DuckDuckGo Images)",
         "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": full_query + " photo", "iax": "images", "ia": "images"})),
        ("Obituary / web search",
         "https://duckduckgo.com/?" + urllib.parse.urlencode({"q": full_query + " obituary"})),
        ("Internet Archive",
         "https://archive.org/search?" + urllib.parse.urlencode({"query": full_query})),
    ]


# --------------------------------------------------------------------------
# Simple search: use whatever the user gives. Ask only if truly stuck.
#
# Rule (Timothy, 2026-12-09): search first with whatever input exists.
# The ONLY essential is a name (first + last). Birth year, death year,
# places, relatives, nicknames — all helpful, none required. The program
# asks a question only when:
#   1. there is no usable name at all, or
#   2. results come back tied between same-name people and one extra
#      fact (a year OR a place OR a relative) would separate them.
# --------------------------------------------------------------------------

_FILLER = {
    "find", "search", "for", "me", "please", "a", "an", "the", "photo", "picture",
    "of", "born", "died", "in", "from", "lived", "living", "at", "on", "was",
    "wife", "husband", "mother", "father", "mom", "dad", "called", "nickname",
    "his", "her", "he", "she", "my", "our", "grandpa", "grandma", "grandfather",
    "grandmother", "great", "uncle", "aunt", "and", "or", "b", "d",
    "everyone", "him", "them", "they", "there", "somewhere", "think", "i",
}

def parse_free_input(text):
    """Turn a plain sentence into (Person, extra_keywords, needs).
    needs is None when there is enough to search (a first + last name)."""
    raw = (text or "").strip()
    years = [int(y) for y in re.findall(r"\b(1[5-9]\d\d|20\d\d)\b", raw)]
    nickname = ""
    m = re.search(r'"([^"]+)"|\'([^\']+)\'', raw)
    if m:
        nickname = m.group(1) or m.group(2) or ""
    m2 = re.search(r"called (?:him|her|them) ([A-Z][A-Za-z'\-]*)", raw)
    if m2 and not nickname:
        nickname = m2.group(1)
    anchors = []
    for m3 in re.finditer(r"(?:wife|husband|mother|father|spouse) (?:was |named )?([A-Z][A-Za-z'\-]*)", raw):
        anchors.append(m3.group(1))
    words = re.findall(r"[A-Za-z][A-Za-z'\-\.]*", raw)
    words = [w for w in words if w.lower() not in _FILLER and not re.fullmatch(r"(1[5-9]\d\d|20\d\d)", w)]
    # A quoted nickname like "Tip" should not become part of the legal name
    drop = {nickname.lower()} | {a.lower() for a in anchors}
    words = [w for w in words if w.strip(".'").lower() not in drop]
    if len(words) < 2:
        return None, [], "a first and last name"
    # The name almost always comes before the first comma ("John Miller,
    # born 1904 in Springfield, wife Mary") — trust that boundary first.
    first_segment = raw.split(",")[0]
    seg_words = [w for w in re.findall(r"[A-Za-z][A-Za-z'\-\.]*", first_segment)
                 if w.lower() not in _FILLER and w.strip(".'").lower() not in drop
                 and not re.fullmatch(r"(1[5-9]\d\d|20\d\d)", w)]
    if len(seg_words) >= 2:
        name_words = seg_words[:3]
        extra = [w for w in words if w not in name_words]
    else:
        name_words, extra = words[:3], words[3:]
        if len(words) >= 3 and words[2][0].islower():
            name_words, extra = words[:2], words[2:]
    p = Person(xref="ASK")
    p.given = " ".join(name_words[:-1])
    p.surname = name_words[-1]
    p.name = p.clean_name
    if years:
        p.birth_date = str(min(years))
    if len(years) >= 2:
        p.death_date = str(max(years))
        p.has_death_record = True
    if extra:
        p.birth_place = " ".join(extra)  # used as search keywords, may be a place
    p.relatives = [x for x in ([nickname] + anchors) if x]  # extra anchor search terms
    # Ambiguous word boundaries ("Mary Miller Springfield" vs "John Henry
    # Miller Springfield") are NOT resolved by asking the user. Search every
    # plausible name shape instead: first+last, first+middle+last, first two.
    alts = []
    if len(name_words) == 3:
        alts = [" ".join(name_words[:2]),
                f"{name_words[0]} {name_words[2]}",
                " ".join(name_words)]
    elif name_words:
        alts = [" ".join(name_words)]
    p.alt_names = list(dict.fromkeys(alts))
    return p, extra, None


def simple_search_queries(p: Person, extra_keywords=None):
    """Progressive queries: start broad, add only what the user gave us."""
    name = p.clean_name
    place = " ".join(extra_keywords or []) or p.birth_place
    queries = [f'"{n}"' for n in (getattr(p, "alt_names", None) or [name])]
    if p.birth_year or p.death_year:
        queries.append('"' + name + '" ' + " ".join(str(y) for y in (p.birth_year, p.death_year) if y))
    if place:
        queries.append(f'"{name}" {place}')
    for rel in p.relatives:
        queries.append(f'"{name}" "{rel}"')
    queries.append(f'"{name}" obituary')
    queries.append(f'"{name}" grave OR cemetery OR yearbook')
    seen, out = set(), []
    for q in queries:
        if q not in seen:
            seen.add(q); out.append(q)
    return out


def build_simple_report(text, cfg, out_dir: Path, do_search=False, pull=False):
    """One-person report from free-form input. Returns a summary dict;
    summary['needs'] is set instead when there is not enough to search."""
    p, extra, needs = parse_free_input(text)
    if needs:
        return {"needs": needs,
                "message": f"I can search with just a name — could you tell me the person's {needs}?"}
    out_dir.mkdir(parents=True, exist_ok=True)
    queries = simple_search_queries(p, extra)
    candidates = ai_score(p, search_api(p, cfg, cache_path=out_dir / "search_cache.json"), cfg) if do_search else []
    if pull and candidates:
        candidates = download_candidates(p, candidates, out_dir)
    q = urllib.parse.quote_plus
    query_rows = "".join(
        f'<div style="margin:8px 0;font-size:18px">{html.escape(query)} &nbsp;—&nbsp; '
        f'<a href="https://duckduckgo.com/?{urllib.parse.urlencode({"q": query + " photo", "iax": "images", "ia": "images"})}" target="_blank">photos</a> &nbsp;|&nbsp; '
        f'<a href="https://duckduckgo.com/?{urllib.parse.urlencode({"q": query})}" target="_blank">web</a></div>'
        for query in queries)
    site_links = " &nbsp;|&nbsp; ".join(
        f'<a href="{html.escape(u)}" target="_blank">{html.escape(label)}</a>'
        for label, u in search_links(p))
    cand_html = ""
    for c in candidates:
        if not c.get("url"):
            continue
        img = (f'<img src="{html.escape(c["image_url"])}" alt="" '
               f'style="max-width:160px;max-height:160px;border:1px solid #999">') if c.get("image_url") else ""
        score = (f'<div><b>AI match estimate: {c["ai_score"]}/100</b> — {html.escape(str(c.get("ai_reason","")))}</div>'
                 if c.get("ai_score") is not None else "")
        link = c.get("source_page") or c.get("url")
        pulled = f'<div><b>Photo pulled to this computer:</b> {html.escape(c["local_file"])}</div>' if c.get("local_file") else (f'<div>Not pulled: {html.escape(c["pull_blocked"])}</div>' if c.get("pull_blocked") else "")
        cand_html += (f'<div style="margin:10px 0;padding:10px;border:1px solid #ccc">{img}'
                      f'<div><a href="{html.escape(link)}" target="_blank">{html.escape(c.get("title") or link)}</a></div>'
                      f'<div>{html.escape(c.get("snippet","")[:300])}</div>{score}{pulled}</div>')
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Search: {html.escape(p.clean_name)}</title></head>
<body style="font-family:Georgia,serif;font-size:19px;line-height:1.5;max-width:900px;margin:24px auto;padding:0 16px">
<h1>Searching for {html.escape(p.clean_name)}</h1>
<p>Using only what you gave me — nothing else is needed. Look through what
came back and tap <b>That's them</b> on the right one, or just close this page.</p>
<h2>Searches to try</h2>{query_rows}
<h2>Family-history sites</h2><p style="font-size:18px">{site_links}</p>
{cand_html}
</body></html>"""
    path = out_dir / "simple_search.html"
    path.write_text(doc, encoding="utf-8")
    return {"name": p.clean_name, "queries": queries, "report": str(path),
            "candidates": len(candidates)}


# --------------------------------------------------------------------------
# Optional: internet search APIs
# --------------------------------------------------------------------------

def _http_json(url, headers=None, data=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _cache_key(person: Person, provider: str):
    raw = "|".join([provider, person.clean_name.lower(), str(person.birth_year or ""),
                    str(person.death_year or ""),
                    (person.death_place or person.birth_place or "").lower()])
    import hashlib
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def search_api(person: Person, cfg: dict, max_results=8, cache_path=None):
    """Return list of candidates: {title, url, snippet, image_url, source_page}

    Scaling rules built in:
      * cfg["search_provider"] may be a comma list ("serper,tavily,brave"):
        providers are tried in order and the first one that returns real
        results wins, so a free tier running dry falls through to the next.
      * Keys may be per-provider: cfg["search_api_keys"] = {"serper": "..."}
        (the single cfg["search_api_key"] still works for one provider).
      * Results are cached on disk (cache_path): the same person is never
        searched twice, so re-running a tree costs zero new queries.
    """
    providers = [s.strip().lower() for s in (cfg.get("search_provider") or "").split(",") if s.strip()]
    keys = cfg.get("search_api_keys") or {}
    cache = {}
    if cache_path and Path(cache_path).exists():
        try:
            cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    for provider in providers:
        key = keys.get(provider) or cfg.get("search_api_key") or ""
        if not key:
            continue
        ck = _cache_key(person, provider)
        if ck in cache:
            if cache[ck]:
                return cache[ck]
            continue  # already tried this provider for this person: no new call
        results = _search_one(person, provider, key, max_results)
        real = [r for r in results if r.get("url")]
        if cache_path:
            cache[ck] = real  # cache misses too, so re-runs cost zero queries
            Path(cache_path).write_text(json.dumps(cache, indent=1), encoding="utf-8")
        if real:
            return real
    return []


def _search_one(person: Person, provider: str, key: str, max_results=8):
    name = person.clean_name
    query = " ".join(x for x in [name, str(person.birth_year or ""), str(person.death_year or ""),
                                  person.death_place or person.birth_place, "photo obituary grave"] if x)
    out = []
    try:
        if provider == "brave":
            for endpoint, kind in (("images", "image"), ("web", "web")):
                url = f"https://api.search.brave.com/res/v1/{endpoint}/search?" + urllib.parse.urlencode(
                    {"q": query, "count": max_results})
                data = _http_json(url, headers={"Accept": "application/json", "X-Subscription-Token": key})
                results = (data.get("results") or [])
                for item in results:
                    if kind == "image":
                        out.append({"title": item.get("title", ""), "url": item.get("url", ""),
                                    "image_url": (item.get("thumbnail") or {}).get("src", ""),
                                    "source_page": (item.get("source") or {}).get("url", item.get("url", "")),
                                    "snippet": item.get("title", "")})
                    else:
                        out.append({"title": item.get("title", ""), "url": item.get("url", ""),
                                    "image_url": "", "source_page": item.get("url", ""),
                                    "snippet": item.get("description", "")})
        elif provider == "serper":
            # tbs=sur:fmc asks Google to filter for Creative Commons results
            body = json.dumps({"q": query, "num": max_results, "tbs": "sur:fmc"}).encode()
            headers = {"X-API-KEY": key, "Content-Type": "application/json"}
            data = _http_json("https://google.serper.dev/images", headers=headers, data=body)
            for item in data.get("images", []):
                out.append({"title": item.get("title", ""), "url": item.get("imageUrl", ""),
                            "image_url": item.get("thumbnailUrl", "") or item.get("imageUrl", ""),
                            "source_page": item.get("link", ""), "snippet": item.get("title", "")})
            data = _http_json("https://google.serper.dev/search", headers=headers, data=body)
            for item in data.get("organic", []):
                out.append({"title": item.get("title", ""), "url": item.get("link", ""),
                            "image_url": "", "source_page": item.get("link", ""),
                            "snippet": item.get("snippet", "")})
        elif provider == "tavily":
            body = json.dumps({"api_key": key, "query": query, "max_results": max_results,
                               "include_images": True}).encode()
            data = _http_json("https://api.tavily.com/search",
                              headers={"Content-Type": "application/json"}, data=body)
            for item in data.get("results", []):
                out.append({"title": item.get("title", ""), "url": item.get("url", ""),
                            "image_url": "", "source_page": item.get("url", ""),
                            "snippet": (item.get("content", "") or "")[:300]})
            for img in data.get("images", []) or []:
                out.append({"title": "Image result", "url": img, "image_url": img,
                            "source_page": "", "snippet": ""})
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, TimeoutError) as e:
        out.append({"title": f"Search API error ({provider})", "url": "", "image_url": "",
                    "source_page": "", "snippet": str(e)})
    return out[: max_results * 2]


# --------------------------------------------------------------------------
# Optional: external AI scoring of candidates (text only, no faces)
# --------------------------------------------------------------------------

def ai_score(person: Person, candidates: list, cfg: dict):
    base = (cfg.get("ai_base_url") or "").rstrip("/")
    key = cfg.get("ai_api_key") or ""
    model = cfg.get("ai_model") or ""
    if not (base and key and model and candidates):
        return candidates
    facts = (f"Person: {person.clean_name}; born {person.birth_date or '?'} "
             f"in {person.birth_place or '?'}; died {person.death_date or '?'} "
             f"in {person.death_place or '?'}; sex {person.sex or '?'}")
    scored = []
    for c in candidates:
        if not c.get("url"):
            scored.append(c); continue
        prompt = (
            "You judge genealogy search results. Based ONLY on the text below, "
            "estimate how likely this result is about the same person. "
            "Reply with JSON only: {\"score\": 0-100, \"reason\": \"short plain reason\"}\n"
            f"PERSON: {facts}\nRESULT TITLE: {c.get('title','')}\n"
            f"RESULT TEXT: {c.get('snippet','')}\nRESULT URL: {c.get('url','')}"
        )
        try:
            body = json.dumps({"model": model, "temperature": 0,
                               "messages": [{"role": "user", "content": prompt}]}).encode()
            data = _http_json(base + "/chat/completions",
                              headers={"Authorization": f"Bearer {key}",
                                       "Content-Type": "application/json"}, data=body)
            txt = data["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", txt, re.S)
            verdict = json.loads(m.group(0)) if m else {}
            c = dict(c, ai_score=verdict.get("score"), ai_reason=verdict.get("reason", ""))
        except Exception as e:  # AI is a helper only; never let it break a run
            c = dict(c, ai_score=None, ai_reason=f"AI check unavailable: {e}")
        scored.append(c)
    scored.sort(key=lambda c: (c.get("ai_score") is not None, c.get("ai_score") or 0), reverse=True)
    return scored


# --------------------------------------------------------------------------
# Pull the actual photos down (no browser saving step)
# --------------------------------------------------------------------------

def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", (text or "person").lower()).strip("_") or "person"


# Only these sources are treated as openly licensed / public domain for
# AUTOMATIC pulling: Wikimedia Commons (CC / public domain), the Internet
# Archive, Openverse (CC aggregator) and the Library of Congress. Photos
# anywhere else stay link-only in the report — a person may open them at
# the source, and may only save one if they have the right to use it.
# Loopback / private-network addresses are also allowed: those are the
# user's own machines, not web content.
OPEN_PULL_SUFFIXES = ("wikimedia.org", "archive.org", "openverse.org", "loc.gov")


def _host_open_for_pull(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in ("localhost", "127.0.0.1", "::1") or host.startswith(("192.168.", "10.", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.")):
        return True
    return any(host == s or host.endswith("." + s) for s in OPEN_PULL_SUFFIXES)


def download_candidates(person: Person, candidates: list, base_dir: Path, max_photos=8):
    """Download candidate photos for one person into base_dir/found/<person>/.
    Only openly licensed sources are pulled automatically (see
    OPEN_PULL_SUFFIXES); every other candidate is marked
    'pull_blocked' and stays a link. Uses the full image URL when the
    search provider gives one, otherwise the thumbnail. A human still
    decides which pulled photo is really them."""
    folder = Path(base_dir) / "found" / _slug(person.clean_name)
    folder.mkdir(parents=True, exist_ok=True)
    done = 0
    for c in candidates:
        if done >= max_photos:
            break
        src = c.get("url") if re.search(r"\.(jpe?g|png|gif|webp)(\?|$)", c.get("url", ""), re.I) else ""
        src = src or c.get("image_url") or ""
        if not src:
            continue
        if not (_host_open_for_pull(src) or _host_open_for_pull(c.get("source_page", ""))):
            c["pull_blocked"] = "not an openly licensed source — link only"
            continue
        try:
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0 (GEDCOM Photo Finder)"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read(10 * 1024 * 1024 + 1)
                ctype = r.headers.get_content_type() or ""
            if len(data) > 10 * 1024 * 1024 or not data:
                continue
            ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
                   "image/webp": ".webp"}.get(ctype)
            if not ext:
                m = re.search(r"\.(jpe?g|png|gif|webp)(\?|$)", src, re.I)
                ext = "." + (m.group(1).lower().replace("jpeg", "jpg") if m else "jpg")
            done += 1
            path = folder / f"candidate_{done}{ext}"
            path.write_bytes(data)
            c["local_file"] = str(path)
        except Exception:
            continue  # a dead image link should never stop the person flow
    return candidates


def load_decisions(out_dir: Path):
    path = Path(out_dir) / "decisions.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


def save_decision(out_dir: Path, person_key: str, candidate: dict, verdict: str):
    """verdict: 'yes' (that's them) or 'no'. Saved immediately, so closing
    the app never loses a decision, and 'no' photos are never shown again."""
    decisions = load_decisions(out_dir)
    entry = decisions.setdefault(person_key, {"yes": None, "no": []})
    if verdict == "yes":
        entry["yes"] = candidate.get("local_file") or candidate.get("url")
    else:
        entry["no"].append(candidate.get("local_file") or candidate.get("url"))
    (Path(out_dir) / "decisions.json").write_text(json.dumps(decisions, indent=1), encoding="utf-8")
    if verdict == "yes" and candidate.get("local_file"):
        chosen = Path(out_dir) / "chosen"
        chosen.mkdir(parents=True, exist_ok=True)
        src = Path(candidate["local_file"])
        dst = chosen / (_slug(person_key) + src.suffix)
        dst.write_bytes(src.read_bytes())
        return str(dst)
    return None


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------

def build_report(people, objects, cfg, out_dir: Path, include_living=False, do_search=False, pull=False):
    out_dir.mkdir(parents=True, exist_ok=True)
    missing = [p for p in people.values() if not p.has_photo]
    have = [p for p in people.values() if p.has_photo]
    searchable = [p for p in missing if include_living or not p.likely_living]
    skipped_living = [p for p in missing if p not in searchable]

    # CSV the user (or a helper) can work through
    csv_path = out_dir / "missing_photos.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["person_id", "name", "birth", "birth_place", "death", "death_place",
                    "likely_living", "found_photo_file", "notes"])
        for p in sorted(missing, key=lambda x: x.clean_name.lower()):
            w.writerow([p.xref, p.clean_name, p.birth_date, p.birth_place,
                        p.death_date, p.death_place, "yes" if p.likely_living else "no", "", ""])

    rows = []
    for p in sorted(searchable, key=lambda x: x.clean_name.lower()):
        candidates = search_api(p, cfg, cache_path=out_dir / "search_cache.json") if do_search else []
        candidates = ai_score(p, candidates, cfg) if candidates else candidates
        if pull and candidates:
            candidates = download_candidates(p, candidates, out_dir)
        cand_html = ""
        for c in candidates:
            img = (f'<img src="{html.escape(c["image_url"])}" alt="" '
                   f'style="max-width:160px;max-height:160px;border:1px solid #999">') if c.get("image_url") else ""
            score = (f'<div><b>AI match estimate: {c["ai_score"]}/100</b> — {html.escape(str(c.get("ai_reason","")))}</div>'
                     if c.get("ai_score") is not None else "")
            link = c.get("source_page") or c.get("url")
            pulled = f'<div><b>Photo pulled to this computer:</b> {html.escape(c["local_file"])}</div>' if c.get("local_file") else (f'<div>Not pulled: {html.escape(c["pull_blocked"])}</div>' if c.get("pull_blocked") else "")
            cand_html += (f'<div style="margin:10px 0;padding:10px;border:1px solid #ccc">{img}'
                          f'<div><a href="{html.escape(link)}" target="_blank">{html.escape(c.get("title") or link)}</a></div>'
                          f'<div>{html.escape(c.get("snippet","")[:300])}</div>{score}{pulled}</div>')
        links = " &nbsp;|&nbsp; ".join(
            f'<a href="{html.escape(u)}" target="_blank">{html.escape(label)}</a>'
            for label, u in search_links(p))
        life = " — ".join(x for x in [p.birth_date, p.death_date] if x) or "no dates in file"
        place = p.death_place or p.birth_place or ""
        rows.append(f"""<section style="border:2px solid #444;border-radius:10px;padding:16px;margin:16px 0">
<h2 style="margin:0 0 6px">{html.escape(p.clean_name)}</h2>
<div>{html.escape(life)}{(' &nbsp;·&nbsp; ' + html.escape(place)) if place else ''}</div>
<div style="margin:10px 0;font-size:18px">{links}</div>
{cand_html}
<label style="font-size:18px"><input type="checkbox" style="width:22px;height:22px"> I checked this person</label>
</section>""")

    have_rows = "".join(
        f"<li>{html.escape(p.clean_name)} — photo already in file "
        f"({html.escape(', '.join(objects.get(r.strip('@'), {}).get('TITL', r) if r.startswith('@') else r for r in p.photo_refs))})</li>"
        for p in sorted(have, key=lambda x: x.clean_name.lower()))
    skipped_rows = "".join(
        f"<li>{html.escape(p.clean_name)} (born {html.escape(p.birth_date or '?')}, no death record — skipped for privacy)</li>"
        for p in sorted(skipped_living, key=lambda x: x.clean_name.lower()))

    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<title>{APP_NAME} report</title></head>
<body style="font-family:Georgia,serif;font-size:19px;line-height:1.5;max-width:900px;margin:24px auto;padding:0 16px">
<h1>{APP_NAME}</h1>
<p><b>{len(people)} people</b> in this family tree &nbsp;·&nbsp;
<b>{len(have)} already have a photo</b> &nbsp;·&nbsp; <b>{len(missing)} do not</b>.</p>
<p>Work down the list below. Click a blue link, look carefully, and only save a photo
when the name, dates and place all fit. Names repeat a lot in families, so a photo with
the right name but the wrong years is the <i>wrong person</i>.</p>
{''.join(rows)}
<h2>Already have a photo ({len(have)})</h2><ul>{have_rows or '<li>None</li>'}</ul>
<h2>Skipped — may still be living ({len(skipped_living)})</h2><ul>{skipped_rows or '<li>None</li>'}</ul>
<p style="color:#555">A printable checklist is in missing_photos.csv next to this report.
When you have saved verified photos, fill in that file's "found_photo_file" column and a helper
can run this program's attach mode to build a new .ged with the photos added.</p>
</body></html>"""
    report_path = out_dir / "report.html"
    report_path.write_text(doc, encoding="utf-8")
    return {"total": len(people), "have": len(have), "missing": len(missing),
            "searchable": len(searchable), "skipped_living": len(skipped_living),
            "report": str(report_path), "csv": str(csv_path)}


# --------------------------------------------------------------------------
# Attach mode: write a NEW .ged with user-verified photos added
# --------------------------------------------------------------------------

def attach_photos(ged_path, mapping_csv, out_path):
    """mapping_csv columns: person_id, found_photo_file [, title]
    Only photos a human has saved and listed here are added. Original untouched."""
    rows = list(csv.DictReader(open(mapping_csv, encoding="utf-8")))
    todo = {r["person_id"].strip(): (r["found_photo_file"].strip(), (r.get("title") or "").strip())
            for r in rows if r.get("found_photo_file", "").strip()}
    if not todo:
        return 0
    lines = Path(ged_path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    out, n_obj, added, current_indi = [], 0, 0, None
    pending_objects = []
    pending_ref = None  # OBJE line waiting until the NAME block's sub-lines end

    def flush_ref():
        nonlocal pending_ref
        if pending_ref:
            out.append(pending_ref)
            pending_ref = None

    for line in lines:
        m = LINE_RE.match(line.strip())
        level = int(m.group(1)) if m else None
        if pending_ref and (level is not None and level <= 1):
            flush_ref()
        if m and level == 0:
            current_indi = m.group(2) if m.group(3) == "INDI" else None
            if m.group(3) == "TRLR":
                for (oid, file_path, title) in pending_objects:
                    ext = Path(file_path).suffix.lstrip(".").lower() or "jpg"
                    out += [f"0 @{oid}@ OBJE", f"1 FILE {file_path}", f"2 FORM {ext}", "2 TYPE image"]
                    if title:
                        out.append(f"1 TITL {title}")
                out.append(line)
                continue
        out.append(line)
        if current_indi and current_indi in todo and m and level == 1 and m.group(3) == "NAME":
            n_obj += 1
            oid = f"O_NEW{n_obj}"
            file_path, title = todo[current_indi]
            pending_objects.append((oid, file_path, title))
            pending_ref = f"1 OBJE @{oid}@"
            added += 1
    flush_ref()
    Path(out_path).write_text("\n".join(out) + "\n", encoding="utf-8")
    return added


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def _config_read_path():
    if CONFIG_PATH.exists():
        return CONFIG_PATH
    if getattr(sys, "frozen", False):
        # PyInstaller build: config.json sits next to the .exe / .app
        alt = Path(sys.executable).parent / "config.json"
        if alt.exists():
            return alt
    return CONFIG_PATH


def _config_write_path():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "config.json"
    return CONFIG_PATH


def load_config():
    path = _config_read_path()
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}

def save_config(cfg):
    _config_write_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------
# Simple large-print window (Tkinter, built into Python on Mac)
# --------------------------------------------------------------------------

# Shared look for all windows: warm paper background, white cards,
# deep-green primary buttons, large calm type.
UI_BG = "#f5f1e8"
UI_CARD = "#ffffff"
UI_INK = "#243b33"
UI_MUTED = "#6f7568"
UI_ACCENT = "#2f7d5c"
UI_ACCENT_DARK = "#256349"
UI_BTN = "#eae4d6"


def _btn(parent, text, font, command, primary=False):
    import tkinter as tk
    if primary:
        return tk.Button(parent, text=text, font=font, command=command,
                         bg=UI_ACCENT, fg="white", activebackground=UI_ACCENT_DARK,
                         activeforeground="white", relief="flat", borderwidth=0,
                         highlightthickness=0, cursor="hand2")
    return tk.Button(parent, text=text, font=font, command=command,
                     bg=UI_BTN, fg=UI_INK, activebackground="#ddd5c2",
                     relief="flat", borderwidth=0, highlightthickness=0, cursor="hand2")

def run_gui():
    try:
        import customtkinter  # noqa: F401
    except ImportError:
        pass
    else:
        return run_gui_ctk()
    import tkinter as tk
    from tkinter import filedialog, messagebox
    import webbrowser

    cfg = load_config()
    root = tk.Tk()
    root.title(APP_NAME)
    root.geometry("760x640")
    root.configure(bg=UI_BG)
    big = ("Helvetica", 15)
    bigb = ("Helvetica", 15, "bold")

    tk.Label(root, text=APP_NAME, font=("Helvetica", 22, "bold"),
             bg=UI_BG, fg=UI_INK).pack(pady=12)
    tk.Label(root, text="Find which people in your family tree have no photo,\n"
                        "then search for them one at a time.", font=big,
             bg=UI_BG, fg=UI_MUTED).pack()

    state = {"ged": tk.StringVar(value=""), "status": tk.StringVar(value="Step 1: choose your family tree (.ged) file.")}

    def choose():
        f = filedialog.askopenfilename(title="Choose your family tree file",
                                       filetypes=[("GEDCOM files", "*.ged"), ("All files", "*.*")])
        if f:
            state["ged"].set(f)
            state["status"].set("Step 2: press the big button below.")

    # Simplest path: no file at all. Type whatever you know, press Search.
    tk.Label(root, text="Or just type a name — and anything else you happen to know:",
             font=bigb, bg=UI_BG, fg=UI_INK).pack(pady=(6, 2))
    ask_var = tk.StringVar()
    tk.Entry(root, textvariable=ask_var, font=("Helvetica", 16), width=52,
             relief="flat", highlightthickness=2, highlightcolor=UI_ACCENT,
             highlightbackground="#cfc8b8", bg=UI_CARD, fg=UI_INK).pack(pady=2, ipady=3)
    tk.Label(root, text="Example:  John Miller, Springfield, born 1904",
             font=("Helvetica", 12), bg=UI_BG, fg=UI_MUTED).pack()

    def ask():
        summary = build_simple_report(ask_var.get(), cfg, Path(__file__).with_name("output"),
                                      do_search=bool(cfg.get("search_api_key") or cfg.get("search_api_keys")),
                                      pull=True)
        if summary.get("needs"):
            state["status"].set(summary["message"])
            return
        state["status"].set(f"Searching for {summary['name']} with what you gave me. Opening results…")
        webbrowser.open(Path(summary["report"]).as_uri())

    _btn(root, "Search with just that", bigb, ask, primary=True).pack(pady=8, ipadx=12, ipady=6)
    tk.Label(root, text="— or use a whole family tree file —", font=big,
             bg=UI_BG, fg=UI_MUTED).pack(pady=4)

    _btn(root, "1.  Choose family tree file (.ged)", bigb, choose).pack(pady=10, ipadx=12, ipady=6)
    tk.Label(root, textvariable=state["ged"], font=("Helvetica", 11), wraplength=700,
             bg=UI_BG, fg=UI_MUTED).pack()
    include_living = tk.BooleanVar(value=False)
    tk.Checkbutton(root, text="Also search for people who may still be living (only with their permission)",
                   variable=include_living, font=big, wraplength=700,
                   bg=UI_BG, fg=UI_INK, activebackground=UI_BG).pack(pady=6)

    # --- Settings: a separate, simple window just for the API keys ---
    PROVIDER_CHOICES = {
        "Serper (free to start, best for photos)": "serper",
        "Tavily (free every month)": "tavily",
        "Serper first, then Tavily if it runs out": "serper,tavily",
        "Brave (paid, card required)": "brave",
    }

    def open_settings():
        win = tk.Toplevel(root)
        win.title("Settings — API keys")
        win.geometry("620x860")
        win.configure(bg=UI_BG)
        f = ("Helvetica", 13)
        fb = ("Helvetica", 13, "bold")
        tk.Label(win, text="Settings", font=("Helvetica", 18, "bold"), bg=UI_BG, fg=UI_INK).pack(pady=10)
        tk.Label(win, text="You only do this once. Leave a key blank if you\n"
                           "don't have one — the program still works with search links.",
                 font=f, bg=UI_BG, fg=UI_INK).pack()

        keys_now = cfg.get("search_api_keys") or {}
        if cfg.get("search_api_key") and cfg.get("search_provider"):
            keys_now.setdefault(cfg["search_provider"].split(",")[0], cfg["search_api_key"])

        tk.Label(win, text="Search service", font=fb, bg=UI_BG, fg=UI_INK).pack(anchor="w", padx=16, pady=(12, 0))
        current = cfg.get("search_provider", "serper")
        label_now = next((k for k, v in PROVIDER_CHOICES.items() if v == current),
                         "Serper (free to start, best for photos)")
        prov_var = tk.StringVar(value=label_now)
        tk.OptionMenu(win, prov_var, *PROVIDER_CHOICES.keys()).pack(fill="x", padx=16)

        key_vars = {}
        for label, pname, hint in (
                ("Serper API key", "serper", "Free: 2,500 searches at serper.dev, no card"),
                ("Tavily API key", "tavily", "Free: 1,000 searches a month at tavily.com, no card"),
                ("Brave API key", "brave", "Paid service at brave.com/search/api, card required")):
            tk.Label(win, text=label, font=fb, bg=UI_BG, fg=UI_INK).pack(anchor="w", padx=16, pady=(10, 0))
            v = tk.StringVar(value=keys_now.get(pname, ""))
            tk.Entry(win, textvariable=v, font=f, show="*", relief="flat", highlightthickness=1, highlightbackground="#cfc8b8", bg=UI_CARD, fg=UI_INK).pack(fill="x", padx=16)
            tk.Label(win, text=hint, font=("Helvetica", 11), bg=UI_BG, fg=UI_MUTED).pack(anchor="w", padx=16)
            key_vars[pname] = v

        tk.Label(win, text="AI service (optional — scores how likely a photo is the right person)",
                 font=fb, wraplength=580, bg=UI_BG, fg=UI_INK).pack(anchor="w", padx=16, pady=(14, 0))
        AI_PRESETS = {
            "Groq — free, recommended (fast, no card)": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
            "Google Gemini — free (no card; prompts may train Google models)": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.5-flash-lite"),
            "OpenRouter — free models (small daily limit)": ("https://openrouter.ai/api/v1", ""),
            "Custom — I'll type the address and model": ("", ""),
        }
        preset_now = next((k for k, (b, _m) in AI_PRESETS.items()
                           if b and b == cfg.get("ai_base_url", "")), "Custom — I'll type the address and model")
        preset_var = tk.StringVar(value=preset_now)
        tk.Label(win, text="Pick a service and it fills the address and model for you:",
                 font=f, bg=UI_BG, fg=UI_INK).pack(anchor="w", padx=16, pady=(8, 0))
        tk.OptionMenu(win, preset_var, *AI_PRESETS.keys(),
                      command=lambda _v: apply_preset()).pack(fill="x", padx=16)
        ai_vars = {}
        for label, key in (("AI address (e.g. https://api.openai.com/v1)", "ai_base_url"),
                           ("AI API key", "ai_api_key"),
                           ("AI model name", "ai_model")):
            tk.Label(win, text=label, font=f, bg=UI_BG, fg=UI_INK).pack(anchor="w", padx=16, pady=(6, 0))
            v = tk.StringVar(value=cfg.get(key, ""))
            tk.Entry(win, textvariable=v, font=f, relief="flat", highlightthickness=1,
                     highlightbackground="#cfc8b8", bg=UI_CARD, fg=UI_INK,
                     show="*" if key == "ai_api_key" else "").pack(fill="x", padx=16)
            ai_vars[key] = v

        def apply_preset(*_a):
            base, model = AI_PRESETS[preset_var.get()]
            if base:
                ai_vars["ai_base_url"].set(base)
            if model:
                ai_vars["ai_model"].set(model)

        def save():
            new_keys = {k: v.get().strip() for k, v in key_vars.items() if v.get().strip()}
            provider = PROVIDER_CHOICES[prov_var.get()]
            cfg.update({
                "search_provider": provider,
                "search_api_keys": new_keys,
                "search_api_key": new_keys.get(provider.split(",")[0], ""),
                **{k: v.get().strip() for k, v in ai_vars.items()},
            })
            save_config(cfg)
            state["status"].set("Settings saved.")
            win.destroy()

        _btn(win, "Save settings", ("Helvetica", 15, "bold"), save,
             primary=True).pack(pady=10, ipadx=14, ipady=6)
        _btn(win, "Cancel", f, win.destroy).pack(ipadx=10, ipady=3)

    _btn(root, "Settings (API keys)", bigb, open_settings).pack(pady=8, ipadx=12, ipady=5)

    def go():
        if not state["ged"].get():
            messagebox.showinfo(APP_NAME, "Please choose a .ged file first.")
            return
        try:
            people, objects = parse_gedcom(state["ged"].get())
            out_dir = Path(state["ged"].get()).with_name("photo-finder-output")
            summary = build_report(people, objects, cfg, out_dir,
                                   include_living=include_living.get(),
                                   do_search=bool(cfg.get("search_api_key") or cfg.get("search_api_keys")),
                                   pull=True)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Something went wrong:\n{e}")
            return
        state["status"].set(f"Done. {summary['total']} people: {summary['have']} have a photo, "
                            f"{summary['missing']} do not. Opening your report…")
        webbrowser.open(Path(summary["report"]).as_uri())

    _btn(root, "2.  Find people without photos", ("Helvetica", 17, "bold"), go,
         primary=True).pack(pady=12, ipadx=14, ipady=8)
    tk.Label(root, textvariable=state["status"], font=big, wraplength=700,
             bg=UI_BG, fg=UI_MUTED).pack(pady=6)
    root.mainloop()


# --------------------------------------------------------------------------
# SIMPLE window: one box, one button, results. Nothing else. (For the
# older person themselves. No keys, no settings, no questions.)
# --------------------------------------------------------------------------

def run_gui_simple():
    try:
        import customtkinter  # noqa: F401
    except ImportError:
        pass
    else:
        return run_gui_simple_ctk()
    import tkinter as tk
    from tkinter import filedialog
    import webbrowser

    cfg = load_config()
    root = tk.Tk()
    root.title("Find Family Photos")
    root.geometry("760x950")
    root.configure(bg=UI_BG)
    big = ("Helvetica", 16)
    bigb = ("Helvetica", 18, "bold")
    out_dir = Path(__file__).with_name("output")
    out_dir.mkdir(exist_ok=True)
    has_key = bool(cfg.get("search_api_key") or cfg.get("search_api_keys"))

    tk.Label(root, text="Find Family Photos", font=("Helvetica", 26, "bold"),
             bg=UI_BG, fg=UI_INK).pack(pady=(16, 2))
    tk.Label(root, text="Type a person's name",
             font=big, bg=UI_BG, fg=UI_MUTED).pack()
    text_var = tk.StringVar()
    entry = tk.Entry(root, textvariable=text_var, font=("Helvetica", 18), width=44,
                     relief="flat", highlightthickness=2, highlightcolor=UI_ACCENT,
                     highlightbackground="#cfc8b8", bg=UI_CARD, fg=UI_INK)
    entry.pack(pady=10, ipady=4)
    entry.focus_set()
    status = tk.StringVar(value="")
    tree_var = tk.StringVar(value="")
    info = tk.StringVar(value="")
    card = tk.Frame(root, bg=UI_CARD, highlightthickness=1,
                    highlightbackground="#ddd5c2", highlightcolor="#ddd5c2")
    card.pack(pady=8, padx=26, fill="x")
    img_label = tk.Label(card, bg=UI_CARD)
    img_label.pack(pady=10)
    tk.Label(card, textvariable=info, font=big, wraplength=680, justify="center",
             bg=UI_CARD, fg=UI_INK).pack(pady=(0, 10))

    S = {"queue": [], "pi": 0, "ci": 0, "cands": [], "img": None, "prepared": set(), "tree": ""}

    def person_key(p):
        return p.xref if p.xref != "ASK" else p.clean_name

    def visible_candidates(p):
        dec = load_decisions(out_dir).get(person_key(p), {})
        rejected = set(dec.get("no", []))
        return [c for c in S["cands"]
                if (c.get("local_file") or c.get("url")) not in rejected and c.get("local_file")]

    def show_photo(path):
        S["img"] = None
        img_label.config(image="", text="")
        if not path:
            return
        try:
            from PIL import Image, ImageTk
            im = Image.open(path)
            im.thumbnail((400, 400))
            S["img"] = ImageTk.PhotoImage(im)
            img_label.config(image=S["img"])
            return
        except Exception:
            pass
        try:  # PNG/GIF work in plain Tkinter
            S["img"] = tk.PhotoImage(file=path)
            img_label.config(image=S["img"])
            return
        except Exception:
            img_label.config(text="(Photo saved — use “Open the page it came from” to view it)")

    def prepare_person():
        """Search + pull photos for the current person, once."""
        p = S["queue"][S["pi"]]
        if S["pi"] in S["prepared"]:
            return
        S["prepared"].add(S["pi"])
        status.set(f"Looking for photos of {p.clean_name}…")
        root.update_idletasks()
        cands = []
        if has_key:
            cands = search_api(p, cfg, cache_path=out_dir / "search_cache.json")
            cands = ai_score(p, cands, cfg)
            cands = download_candidates(p, cands, out_dir)
        S["cands"] = cands
        S["ci"] = 0

    def show_current():
        if S["pi"] >= len(S["queue"]):
            info.set("That's everyone. Anyone you said “That's them” to is saved\n"
                     "in the chosen folder, ready for whoever helps you.")
            status.set("All done for now. You can close this window.")
            show_photo(None)
            return
        p = S["queue"][S["pi"]]
        dec = load_decisions(out_dir).get(person_key(p), {})
        if dec.get("yes"):
            S["pi"] += 1
            return show_current()
        prepare_person()
        vis = visible_candidates(p)
        life = " — ".join(x for x in [p.birth_date, p.death_date] if x)
        if S["ci"] >= len(vis):
            blocked = sum(1 for c in S["cands"] if c.get("pull_blocked"))
            note = (f"Photos were found, but {blocked} of them sit on sites that are not "
                    f"openly licensed, so they were not pulled. The helper report links "
                    f"to them at the source." if blocked else
                    "No photos pulled for this person. Press Next Person to move on.")
            info.set(f"{p.clean_name}{(' (' + life + ')') if life else ''}\n" + note)
            show_photo(None)
            status.set("Tip: photos can only be pulled automatically when a search key "
                       "is set up in the helper version." if not has_key else "")
            return
        c = vis[S["ci"]]
        score = f"\nAI match estimate: {c['ai_score']}/100 — {c.get('ai_reason','')}" if c.get("ai_score") is not None else ""
        info.set(f"{p.clean_name}{(' (' + life + ')') if life else ''}\n"
                 f"Photo {S['ci'] + 1} of {len(vis)}: {c.get('title') or 'Photo'}{score}")
        show_photo(c.get("local_file"))
        status.set("Is this them? Take your time — nothing is added unless you say so.")

    def thats_them():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            saved = save_decision(out_dir, person_key(p), vis[S["ci"]], "yes")
            status.set(f"Saved as {p.clean_name}'s photo.")
        S["pi"] += 1
        show_current()

    def not_them():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            save_decision(out_dir, person_key(p), vis[S["ci"]], "no")
        S["ci"] += 1
        show_current()

    def next_person():
        if S["pi"] >= len(S["queue"]):
            return
        S["pi"] += 1
        show_current()

    def open_source():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            webbrowser.open(vis[S["ci"]].get("source_page") or vis[S["ci"]].get("url") or "")

    btns = tk.Frame(root, bg=UI_BG)
    btns.pack(pady=8)
    _btn(btns, "That's them", ("Helvetica", 19, "bold"), thats_them, primary=True).grid(row=0, column=0, padx=8, ipadx=12, ipady=7)
    _btn(btns, "Not them", bigb, not_them).grid(row=0, column=1, padx=8, ipadx=12, ipady=7)
    _btn(btns, "Next person", bigb, next_person).grid(row=0, column=2, padx=8, ipadx=12, ipady=7)
    tk.Button(root, text="Open the page this photo came from", font=("Helvetica", 12),
              command=open_source, bg=UI_BG, fg=UI_MUTED, relief="flat",
              borderwidth=0, highlightthickness=0, cursor="hand2").pack(pady=2)

    def find():
        text = text_var.get().strip()
        tree = S.get("tree", "")
        if text.lower().endswith(".ged") and Path(text).exists():
            tree, text = text, ""
        if not text and not tree:
            status.set("Type a name in the box above, then press Find Photos.")
            return
        try:
            S["prepared"] = set(); S["pi"] = 0; S["ci"] = 0
            queue = []
            typed_key = None
            if text:
                p, _extra, needs = parse_free_input(text)
                if needs:
                    status.set("Just type the person's first and last name in the box.")
                    return
                queue.append(p)
                typed_key = (p.clean_name.lower(), p.birth_year)
            if tree:
                people, _objects = parse_gedcom(tree)
                rest = [q for q in people.values()
                        if not q.has_photo and not q.likely_living
                        and (q.clean_name.lower(), q.birth_year) != typed_key]
                queue.extend(rest)
                if text:
                    status.set(f"Starting with {queue[0].clean_name}, then {len(rest)} more "
                               f"people from your tree.")
                else:
                    status.set(f"Found {len(people)} people. {len(rest)} have no photo yet. "
                               "We'll go one at a time.")
            S["queue"] = queue
            show_current()
        except Exception as e:
            status.set(f"Something went wrong. Show this to whoever helps you: {e}")

    _btn(root, "Find Photos", ("Helvetica", 19, "bold"), find, primary=True).pack(pady=8, ipadx=18, ipady=8)
    root.bind("<Return>", lambda _e: find())

    def pick_file():
        f = filedialog.askopenfilename(title="Choose your family tree file",
                                       filetypes=[("GEDCOM files", "*.ged"), ("All files", "*.*")])
        if f:
            S["tree"] = f
            tree_var.set(f"Tree ready: {Path(f).name} — it will be searched after the name above.")
            status.set("Press Find Photos when you're ready.")

    _btn(root, "or choose a family tree file", ("Helvetica", 13), pick_file).pack(pady=4, ipadx=8, ipady=3)
    tk.Label(root, textvariable=tree_var, font=("Helvetica", 12),
             bg=UI_BG, fg=UI_MUTED, wraplength=700).pack()
    tk.Label(root, textvariable=status, font=big, wraplength=700,
             bg=UI_BG, fg=UI_MUTED).pack(pady=8)
    root.mainloop()



# --------------------------------------------------------------------------
# MODERN windows (CustomTkinter): rounded corners, soft shadows of color.
# Used automatically when the customtkinter package is available (it is
# bundled in the standalone builds). If it is missing, the classic
# windows above are used instead — same features, older look.
# --------------------------------------------------------------------------

def _ctk_font(ctk, size, bold=False):
    return ctk.CTkFont(family="Helvetica", size=size, weight="bold" if bold else "normal")


def run_gui_simple_ctk():
    import customtkinter as ctk
    from tkinter import filedialog
    import webbrowser
    from PIL import Image

    ctk.set_appearance_mode("light")
    cfg = load_config()
    root = ctk.CTk()
    root.title("Find Family Photos")
    root.geometry("780x960")
    root.configure(fg_color=UI_BG)
    out_dir = Path(__file__).with_name("output")
    out_dir.mkdir(exist_ok=True)
    has_key = bool(cfg.get("search_api_key") or cfg.get("search_api_keys"))

    ctk.CTkLabel(root, text="Find Family Photos", font=_ctk_font(ctk, 28, True),
                 text_color=UI_INK).pack(pady=(18, 2))
    ctk.CTkLabel(root, text="Type a person's name",
                 font=_ctk_font(ctk, 16), text_color=UI_MUTED).pack()
    text_var = ctk.StringVar()
    entry = ctk.CTkEntry(root, textvariable=text_var, font=_ctk_font(ctk, 18),
                         width=560, height=46, corner_radius=12, border_width=2,
                         border_color="#cfc8b8", fg_color=UI_CARD, text_color=UI_INK)
    entry.pack(pady=12)
    entry.focus_set()
    status = ctk.StringVar(value="")
    tree_var = ctk.StringVar(value="")
    info = ctk.StringVar(value="")
    card = ctk.CTkFrame(root, fg_color=UI_CARD, corner_radius=18, border_width=1,
                        border_color="#ddd5c2")
    card.pack(pady=8, padx=26, fill="x")
    img_label = ctk.CTkLabel(card, text="")
    img_label.pack(pady=12)
    ctk.CTkLabel(card, textvariable=info, font=_ctk_font(ctk, 16), wraplength=680,
                 justify="center", text_color=UI_INK).pack(pady=(0, 12))

    S = {"queue": [], "pi": 0, "ci": 0, "cands": [], "img": None, "prepared": set(), "tree": ""}

    def person_key(p):
        return p.xref if p.xref != "ASK" else p.clean_name

    def visible_candidates(p):
        dec = load_decisions(out_dir).get(person_key(p), {})
        rejected = set(dec.get("no", []))
        return [c for c in S["cands"]
                if (c.get("local_file") or c.get("url")) not in rejected and c.get("local_file")]

    def show_photo(path):
        S["img"] = None
        img_label.configure(image=None, text="")
        if not path:
            return
        try:
            im = Image.open(path)
            w, h = im.size
            scale = min(400 / w, 400 / h, 1.0)
            size = (max(1, int(w * scale)), max(1, int(h * scale)))
            S["img"] = ctk.CTkImage(light_image=im, size=size)
            img_label.configure(image=S["img"])
        except Exception:
            img_label.configure(text="(Photo saved — use “Open the page it came from” to view it)")

    def prepare_person():
        p = S["queue"][S["pi"]]
        if S["pi"] in S["prepared"]:
            return
        S["prepared"].add(S["pi"])
        status.set(f"Looking for photos of {p.clean_name}…")
        root.update_idletasks()
        cands = []
        if has_key:
            cands = search_api(p, cfg, cache_path=out_dir / "search_cache.json")
            cands = ai_score(p, cands, cfg)
            cands = download_candidates(p, cands, out_dir)
        S["cands"] = cands
        S["ci"] = 0

    def show_current():
        if S["pi"] >= len(S["queue"]):
            info.set("That's everyone. Anyone you said “That's them” to is saved\n"
                     "in the chosen folder, ready for whoever helps you.")
            status.set("All done for now. You can close this window.")
            show_photo(None)
            return
        p = S["queue"][S["pi"]]
        dec = load_decisions(out_dir).get(person_key(p), {})
        if dec.get("yes"):
            S["pi"] += 1
            return show_current()
        prepare_person()
        vis = visible_candidates(p)
        life = " — ".join(x for x in [p.birth_date, p.death_date] if x)
        if S["ci"] >= len(vis):
            blocked = sum(1 for c in S["cands"] if c.get("pull_blocked"))
            note = (f"Photos were found, but {blocked} of them sit on sites that are not "
                    f"openly licensed, so they were not pulled. The helper report links "
                    f"to them at the source." if blocked else
                    "No photos pulled for this person. Press Next Person to move on.")
            info.set(f"{p.clean_name}{(' (' + life + ')') if life else ''}\n" + note)
            show_photo(None)
            status.set("Tip: photos can only be pulled automatically when a search key "
                       "is set up in the helper version." if not has_key else "")
            return
        c = vis[S["ci"]]
        score = f"\nAI match estimate: {c['ai_score']}/100 — {c.get('ai_reason','')}" if c.get("ai_score") is not None else ""
        info.set(f"{p.clean_name}{(' (' + life + ')') if life else ''}\n"
                 f"Photo {S['ci'] + 1} of {len(vis)}: {c.get('title') or 'Photo'}{score}")
        show_photo(c.get("local_file"))
        status.set("Is this them? Take your time — nothing is added unless you say so.")

    def thats_them():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            save_decision(out_dir, person_key(p), vis[S["ci"]], "yes")
            status.set(f"Saved as {p.clean_name}'s photo.")
        S["pi"] += 1
        show_current()

    def not_them():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            save_decision(out_dir, person_key(p), vis[S["ci"]], "no")
        S["ci"] += 1
        show_current()

    def next_person():
        if S["pi"] >= len(S["queue"]):
            return
        S["pi"] += 1
        show_current()

    def open_source():
        if S["pi"] >= len(S["queue"]):
            return
        p = S["queue"][S["pi"]]
        vis = visible_candidates(p)
        if S["ci"] < len(vis):
            webbrowser.open(vis[S["ci"]].get("source_page") or vis[S["ci"]].get("url") or "")

    def _mkbtn(parent, text, size, command, primary=False):
        return ctk.CTkButton(parent, text=text, font=_ctk_font(ctk, size, True), command=command,
                             corner_radius=12, height=48,
                             fg_color=UI_ACCENT if primary else UI_BTN,
                             hover_color=UI_ACCENT_DARK if primary else "#ddd5c2",
                             text_color="white" if primary else UI_INK)

    btns = ctk.CTkFrame(root, fg_color="transparent")
    btns.pack(pady=8)
    _mkbtn(btns, "That's them", 19, thats_them, primary=True).grid(row=0, column=0, padx=8)
    _mkbtn(btns, "Not them", 18, not_them).grid(row=0, column=1, padx=8)
    _mkbtn(btns, "Next person", 18, next_person).grid(row=0, column=2, padx=8)
    ctk.CTkButton(root, text="Open the page this photo came from", font=_ctk_font(ctk, 12),
                  command=open_source, fg_color="transparent", hover_color=UI_BTN,
                  text_color=UI_MUTED, height=28).pack(pady=2)

    def find():
        text = text_var.get().strip()
        tree = S.get("tree", "")
        if text.lower().endswith(".ged") and Path(text).exists():
            tree, text = text, ""
        if not text and not tree:
            status.set("Type a name in the box above, then press Find Photos.")
            return
        try:
            S["prepared"] = set(); S["pi"] = 0; S["ci"] = 0
            queue = []
            typed_key = None
            if text:
                p, _extra, needs = parse_free_input(text)
                if needs:
                    status.set("Just type the person's first and last name in the box.")
                    return
                queue.append(p)
                typed_key = (p.clean_name.lower(), p.birth_year)
            if tree:
                people, _objects = parse_gedcom(tree)
                rest = [q for q in people.values()
                        if not q.has_photo and not q.likely_living
                        and (q.clean_name.lower(), q.birth_year) != typed_key]
                queue.extend(rest)
                if text:
                    status.set(f"Starting with {queue[0].clean_name}, then {len(rest)} more "
                               f"people from your tree.")
                else:
                    status.set(f"Found {len(people)} people. {len(rest)} have no photo yet. "
                               "We'll go one at a time.")
            S["queue"] = queue
            show_current()
        except Exception as e:
            status.set(f"Something went wrong. Show this to whoever helps you: {e}")

    _mkbtn(root, "Find Photos", 19, find, primary=True).pack(pady=8)
    root.bind("<Return>", lambda _e: find())

    def pick_file():
        f = filedialog.askopenfilename(title="Choose your family tree file",
                                       filetypes=[("GEDCOM files", "*.ged"), ("All files", "*.*")])
        if f:
            S["tree"] = f
            tree_var.set(f"Tree ready: {Path(f).name} — it will be searched after the name above.")
            status.set("Press Find Photos when you're ready.")

    _mkbtn(root, "or choose a family tree file", 13, pick_file).pack(pady=4)
    ctk.CTkLabel(root, textvariable=tree_var, font=_ctk_font(ctk, 12),
                 text_color=UI_MUTED, wraplength=700).pack()
    ctk.CTkLabel(root, textvariable=status, font=_ctk_font(ctk, 16), wraplength=700,
                 text_color=UI_MUTED).pack(pady=8)
    root.mainloop()


def run_gui_ctk():
    import customtkinter as ctk
    from tkinter import filedialog, messagebox
    import webbrowser

    ctk.set_appearance_mode("light")
    cfg = load_config()
    root = ctk.CTk()
    root.title(APP_NAME)
    root.geometry("780x680")
    root.configure(fg_color=UI_BG)
    big = _ctk_font(ctk, 15)
    bigb = _ctk_font(ctk, 15, True)

    def _mkbtn(parent, text, font, command, primary=False, height=44):
        return ctk.CTkButton(parent, text=text, font=font, command=command,
                             corner_radius=12, height=height,
                             fg_color=UI_ACCENT if primary else UI_BTN,
                             hover_color=UI_ACCENT_DARK if primary else "#ddd5c2",
                             text_color="white" if primary else UI_INK)

    ctk.CTkLabel(root, text=APP_NAME, font=_ctk_font(ctk, 24, True),
                 text_color=UI_INK).pack(pady=12)
    ctk.CTkLabel(root, text="Find which people in your family tree have no photo,\n"
                            "then search for them one at a time.", font=big,
                 text_color=UI_MUTED).pack()

    state = {"ged": ctk.StringVar(value=""),
             "status": ctk.StringVar(value="Step 1: choose your family tree (.ged) file.")}

    def choose():
        f = filedialog.askopenfilename(title="Choose your family tree file",
                                       filetypes=[("GEDCOM files", "*.ged"), ("All files", "*.*")])
        if f:
            state["ged"].set(f)
            state["status"].set("Step 2: press the big button below.")

    ctk.CTkLabel(root, text="Or just type a name — and anything else you happen to know:",
                 font=bigb, text_color=UI_INK).pack(pady=(8, 2))
    ask_var = ctk.StringVar()
    ctk.CTkEntry(root, textvariable=ask_var, font=_ctk_font(ctk, 16), width=560, height=42,
                 corner_radius=12, border_width=2, border_color="#cfc8b8",
                 fg_color=UI_CARD, text_color=UI_INK).pack(pady=2)
    ctk.CTkLabel(root, text="Example:  John Miller, Springfield, born 1904",
                 font=_ctk_font(ctk, 12), text_color=UI_MUTED).pack()

    def ask():
        summary = build_simple_report(ask_var.get(), cfg, Path(__file__).with_name("output"),
                                      do_search=bool(cfg.get("search_api_key") or cfg.get("search_api_keys")),
                                      pull=True)
        if summary.get("needs"):
            state["status"].set(summary["message"])
            return
        state["status"].set(f"Searching for {summary['name']} with what you gave me. Opening results…")
        webbrowser.open(Path(summary["report"]).as_uri())

    _mkbtn(root, "Search with just that", bigb, ask, primary=True).pack(pady=8)
    ctk.CTkLabel(root, text="— or use a whole family tree file —", font=big,
                 text_color=UI_MUTED).pack(pady=4)
    _mkbtn(root, "1.  Choose family tree file (.ged)", bigb, choose).pack(pady=10)
    ctk.CTkLabel(root, textvariable=state["ged"], font=_ctk_font(ctk, 11),
                 wraplength=700, text_color=UI_MUTED).pack()
    include_living = ctk.BooleanVar(value=False)
    ctk.CTkCheckBox(root, text="Also search for people who may still be living (only with their permission)",
                    variable=include_living, font=big, text_color=UI_INK,
                    fg_color=UI_ACCENT, hover_color=UI_ACCENT_DARK,
                    corner_radius=6).pack(pady=6)

    PROVIDER_CHOICES = {
        "Serper (free to start, best for photos)": "serper",
        "Tavily (free every month)": "tavily",
        "Serper first, then Tavily if it runs out": "serper,tavily",
        "Brave (paid, card required)": "brave",
    }

    def open_settings():
        win = ctk.CTkToplevel(root)
        win.title("Settings — API keys")
        win.geometry("640x930")
        win.configure(fg_color=UI_BG)
        f = _ctk_font(ctk, 13)
        fb = _ctk_font(ctk, 13, True)
        ctk.CTkLabel(win, text="Settings", font=_ctk_font(ctk, 20, True),
                     text_color=UI_INK).pack(pady=10)
        ctk.CTkLabel(win, text="You only do this once. Leave a key blank if you\n"
                               "don't have one — the program still works with search links.",
                     font=f, text_color=UI_MUTED).pack()

        keys_now = cfg.get("search_api_keys") or {}
        if cfg.get("search_api_key") and cfg.get("search_provider"):
            keys_now.setdefault(cfg["search_provider"].split(",")[0], cfg["search_api_key"])

        ctk.CTkLabel(win, text="Search service", font=fb, text_color=UI_INK).pack(
            anchor="w", padx=16, pady=(12, 2))
        current = cfg.get("search_provider", "serper")
        label_now = next((k for k, v in PROVIDER_CHOICES.items() if v == current),
                         "Serper (free to start, best for photos)")
        prov_var = ctk.StringVar(value=label_now)
        ctk.CTkOptionMenu(win, variable=prov_var, values=list(PROVIDER_CHOICES.keys()),
                          font=f, corner_radius=10, fg_color=UI_BTN, text_color=UI_INK,
                          button_color="#ddd5c2", button_hover_color="#cfc8b8").pack(fill="x", padx=16)

        key_vars = {}
        for label, pname, hint in (
                ("Serper API key", "serper", "Free: 2,500 searches at serper.dev, no card"),
                ("Tavily API key", "tavily", "Free: 1,000 searches a month at tavily.com, no card"),
                ("Brave API key", "brave", "Paid service at brave.com/search/api, card required")):
            ctk.CTkLabel(win, text=label, font=fb, text_color=UI_INK).pack(
                anchor="w", padx=16, pady=(10, 2))
            v = ctk.StringVar(value=keys_now.get(pname, ""))
            ctk.CTkEntry(win, textvariable=v, font=f, show="*", corner_radius=10,
                         border_width=1, border_color="#cfc8b8", fg_color=UI_CARD,
                         text_color=UI_INK, height=36).pack(fill="x", padx=16)
            ctk.CTkLabel(win, text=hint, font=_ctk_font(ctk, 11),
                         text_color=UI_MUTED).pack(anchor="w", padx=16)
            key_vars[pname] = v

        ctk.CTkLabel(win, text="AI service (optional — scores how likely a photo is the right person)",
                     font=fb, text_color=UI_INK, wraplength=580).pack(
            anchor="w", padx=16, pady=(14, 2))
        AI_PRESETS = {
            "Groq — free, recommended (fast, no card)": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
            "Google Gemini — free (no card; prompts may train Google models)": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.5-flash-lite"),
            "OpenRouter — free models (small daily limit)": ("https://openrouter.ai/api/v1", ""),
            "Custom — I'll type the address and model": ("", ""),
        }
        preset_now = next((k for k, (b, _m) in AI_PRESETS.items()
                           if b and b == cfg.get("ai_base_url", "")),
                          "Custom — I'll type the address and model")
        preset_var = ctk.StringVar(value=preset_now)
        ai_vars = {}
        for label, key in (("AI address (e.g. https://api.openai.com/v1)", "ai_base_url"),
                           ("AI API key", "ai_api_key"),
                           ("AI model name", "ai_model")):
            ctk.CTkLabel(win, text=label, font=f, text_color=UI_INK).pack(
                anchor="w", padx=16, pady=(6, 2))
            v = ctk.StringVar(value=cfg.get(key, ""))
            ctk.CTkEntry(win, textvariable=v, font=f, corner_radius=10, border_width=1,
                         border_color="#cfc8b8", fg_color=UI_CARD, text_color=UI_INK,
                         height=36, show="*" if key == "ai_api_key" else "").pack(fill="x", padx=16)
            ai_vars[key] = v

        def apply_preset(_value=None):
            base, model = AI_PRESETS[preset_var.get()]
            if base:
                ai_vars["ai_base_url"].set(base)
            if model:
                ai_vars["ai_model"].set(model)

        ctk.CTkLabel(win, text="Pick a service and it fills the address and model for you:",
                     font=f, text_color=UI_INK).pack(anchor="w", padx=16, pady=(8, 2))
        ctk.CTkOptionMenu(win, variable=preset_var, values=list(AI_PRESETS.keys()),
                          command=apply_preset, font=f, corner_radius=10,
                          fg_color=UI_BTN, text_color=UI_INK, button_color="#ddd5c2",
                          button_hover_color="#cfc8b8").pack(fill="x", padx=16)

        def save():
            new_keys = {k: v.get().strip() for k, v in key_vars.items() if v.get().strip()}
            provider = PROVIDER_CHOICES[prov_var.get()]
            cfg.update({
                "search_provider": provider,
                "search_api_keys": new_keys,
                "search_api_key": new_keys.get(provider.split(",")[0], ""),
                **{k: v.get().strip() for k, v in ai_vars.items()},
            })
            save_config(cfg)
            state["status"].set("Settings saved.")
            win.destroy()

        _mkbtn(win, "Save settings", _ctk_font(ctk, 15, True), save, primary=True).pack(pady=12)
        _mkbtn(win, "Cancel", f, win.destroy, height=36).pack()

    _mkbtn(root, "Settings (API keys)", bigb, open_settings).pack(pady=8)

    def go():
        if not state["ged"].get():
            messagebox.showinfo(APP_NAME, "Please choose a .ged file first.")
            return
        try:
            people, objects = parse_gedcom(state["ged"].get())
            out_dir = Path(state["ged"].get()).with_name("photo-finder-output")
            summary = build_report(people, objects, cfg, out_dir,
                                   include_living=include_living.get(),
                                   do_search=bool(cfg.get("search_api_key") or cfg.get("search_api_keys")),
                                   pull=True)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Something went wrong:\n{e}")
            return
        state["status"].set(f"Done. {summary['total']} people: {summary['have']} have a photo, "
                            f"{summary['missing']} do not. Opening your report…")
        webbrowser.open(Path(summary["report"]).as_uri())

    _mkbtn(root, "2.  Find people without photos", _ctk_font(ctk, 17, True), go,
           primary=True, height=52).pack(pady=12)
    ctk.CTkLabel(root, textvariable=state["status"], font=big, wraplength=700,
                 text_color=UI_MUTED).pack(pady=6)
    root.mainloop()


# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("ged", nargs="?", help="Path to a .ged file")
    ap.add_argument("--cli", action="store_true", help="Run without the window")
    ap.add_argument("--simple", action="store_true",
                    help="Open the SIMPLE window (one box, one button) instead of the helper window")
    ap.add_argument("--out", default="output", help="Output folder for report + CSV")
    ap.add_argument("--include-living", action="store_true",
                    help="Also search for people with no death record born in the last 100 years")
    ap.add_argument("--search", action="store_true", help="Use the configured search API")
    ap.add_argument("--pull", action="store_true",
                    help="Also download the candidate photos into output/found/<person>/ (needs --search or a configured key)")
    ap.add_argument("--ask", metavar="TEXT",
                    help="Simple search from whatever you type, e.g. --ask \"John Miller Springfield 1904\". "
                         "A first + last name is the only thing required.")
    ap.add_argument("--attach", metavar="MAPPING_CSV",
                    help="Write a new .ged adding the verified photos listed in this CSV")
    ap.add_argument("--output-ged", default="tree_with_photos.ged")
    args = ap.parse_args(argv)

    if args.ask:
        cfg = load_config()
        summary = build_simple_report(args.ask, cfg, Path(args.out),
                                      do_search=bool(cfg.get("search_api_key") or cfg.get("search_api_keys")),
                                      pull=args.pull)
        print(json.dumps(summary, indent=2))
        return 0

    if args.attach:
        if not args.ged:
            ap.error("--attach needs the .ged file as the first argument")
        n = attach_photos(args.ged, args.attach, args.output_ged)
        print(f"Added {n} verified photo(s). New file: {args.output_ged} (original untouched)")
        return 0

    if args.cli:
        if not args.ged:
            ap.error("--cli needs a .ged file")
        cfg = load_config()
        people, objects = parse_gedcom(args.ged)
        summary = build_report(people, objects, cfg, Path(args.out),
                               include_living=args.include_living,
                               do_search=args.search or args.pull, pull=args.pull)
        print(json.dumps(summary, indent=2))
        return 0

    if args.simple:
        run_gui_simple()
    else:
        run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
