"""
avx_research.py - "pick a topic button, press start, the AI finds something new by itself".

Genres (buttons in the bot). Built in:
  tech-news    Hacker News front page + The Verge + Ars Technica RSS
  github-repo  new GitHub repositories of the last 7 days with the most stars (GitHub search API)
  ai-model     Hugging Face trending models + Hacker News search for model launches
  cool-tool    Hacker News "Show HN" + Product Hunt feed (new websites and tools)
  custom       any genre you add in the bot ("web-theme: free website theme prompts websites"): Hacker News keyword search
               + (optional, uses your Gemini key) Gemini with Google Search grounding to find fresh pages.

All built-in sources are free, public and need no key. Gemini then CHOOSES the most video-worthy item that has not been covered
before (the bot remembers what it already made) and gives it an angle. For a screen demo it prefers things that can be shown in
a browser without login/paywall; for an animated explainer any newsworthy item works.
"""
import datetime
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "videobot-research/1.0 (+https://github.com)", "Accept": "application/json, application/xml, text/xml, */*"}

DEFAULT_GENRES = {
    "tech-news": {"label": "💻 Tech news", "desc": "the most interesting technology news and launches this week", "sources": ["hn_front", "rss_verge", "rss_ars"]},
    "github-repo": {"label": "🧰 New GitHub repos", "desc": "brand-new open-source GitHub repositories that are taking off", "sources": ["github_new"]},
    "ai-model": {"label": "🤖 New AI models", "desc": "newly released or trending AI models and AI tools", "sources": ["hf_trending", "hn_ai"]},
    "cool-tool": {"label": "🌐 New websites & tools", "desc": "new free websites and web tools worth showing", "sources": ["hn_show", "producthunt"]},
}


def _get(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _item(title, url, summary="", source="", score=0):
    return {"title": re.sub(r"\s+", " ", title or "").strip()[:140], "url": (url or "").strip(), "summary": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", summary or "")).strip()[:300],
            "source": source, "score": score}


# ----- parsers (pure functions: unit-tested with fixtures) -----------------------------------------------------------------
def parse_hn(data, source="Hacker News"):
    out = []
    for h in (data or {}).get("hits", []):
        title = h.get("title") or h.get("story_title")
        if not title:
            continue
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        out.append(_item(title, url, "", source, h.get("points") or 0))
    return out


def parse_github(data):
    out = []
    for r in (data or {}).get("items", []):
        desc = r.get("description") or ""
        out.append(_item(f"{r.get('full_name')}: {desc}"[:140], r.get("html_url"), f"{desc} Language: {r.get('language')}. Stars: {r.get('stargazers_count')}. Topics: {', '.join(r.get('topics') or [])}", "GitHub", r.get("stargazers_count") or 0))
    return out


def parse_hf(data):
    out = []
    for m in data or []:
        mid = m.get("id") or m.get("modelId")
        if not mid:
            continue
        out.append(_item(f"{mid} ({m.get('pipeline_tag') or 'model'})", f"https://huggingface.co/{mid}", f"Task: {m.get('pipeline_tag')}. Likes: {m.get('likes')}. Downloads: {m.get('downloads')}.", "Hugging Face", (m.get("likes") or 0)))
    return out


def parse_feed(xml_text, source):
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        g = lambda n: next((c for c in it if c.tag.split("}")[-1] == n), None)
        title, link = g("title"), g("link")
        desc = next((e for e in (g("description"), g("summary"), g("content")) if e is not None), None)   # (an Element is falsy when it has no children)
        url = ""
        if link is not None:
            url = link.get("href") or (link.text or "")
        if title is not None and url:
            out.append(_item(title.text or "", url, (desc.text or "") if desc is not None else "", source, 0))
    return out


# ----- fetchers ------------------------------------------------------------------------------------------------------------
def f_hn_front():
    return parse_hn(json.loads(_get("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=25")))


def f_hn_show():
    return parse_hn(json.loads(_get("https://hn.algolia.com/api/v1/search?tags=show_hn&hitsPerPage=25")), "Show HN")


def f_hn_search(query, days=21):
    since = int(time.time()) - days * 86400
    q = urllib.parse.quote(query)
    return parse_hn(json.loads(_get(f"https://hn.algolia.com/api/v1/search?query={q}&tags=story&numericFilters=created_at_i>{since}&hitsPerPage=25")), "Hacker News")


def f_github_new(days=7):
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    h = {"Accept": "application/vnd.github+json"}
    import os
    tok = os.environ.get("GH_API_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return parse_github(json.loads(_get(f"https://api.github.com/search/repositories?q=created:%3E{since}+stars:%3E40&sort=stars&order=desc&per_page=20", h)))


def f_hf_trending():
    return parse_hf(json.loads(_get("https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=20")))


FETCHERS = {
    "hn_front": f_hn_front, "hn_show": f_hn_show, "github_new": f_github_new, "hf_trending": f_hf_trending,
    "hn_ai": lambda: f_hn_search("new AI model release"),
    "rss_verge": lambda: parse_feed(_get("https://www.theverge.com/rss/index.xml"), "The Verge"),
    "rss_ars": lambda: parse_feed(_get("https://feeds.arstechnica.com/arstechnica/index"), "Ars Technica"),
    "producthunt": lambda: parse_feed(_get("https://www.producthunt.com/feed"), "Product Hunt"),
}


def gather(genre, fetchers=None, notify=print):
    """All candidates for a genre from its sources (a source that fails is skipped)."""
    fetchers = fetchers or FETCHERS
    cands = []
    for name in genre.get("sources", []):
        try:
            items = fetchers[name]()
            cands += items
        except Exception as e:
            notify(f"(source {name} unavailable: {type(e).__name__})")
    if genre.get("custom"):
        q = " ".join(re.findall(r"[A-Za-z0-9\-]+", genre.get("desc", genre.get("label", "")))[:7])
        try:
            cands += fetchers.get("hn_search", f_hn_search)(q) if "hn_search" in fetchers else f_hn_search(q)
        except Exception as e:
            notify(f"(keyword search unavailable: {type(e).__name__})")
    seen, out = set(), []
    for c in cands:
        key = (c["url"] or c["title"]).lower().rstrip("/")
        if key in seen or not c["url"]:
            continue
        seen.add(key)
        out.append(c)
    return out


def is_avoided(c, avoid):
    u, t = (c["url"] or "").lower().rstrip("/"), (c["title"] or "").lower()
    return any((a.get("url") or "").lower().rstrip("/") == u or (a.get("title") or "").lower() == t for a in avoid or [])


PICK_SYSTEM = """You are the producer of a short tech video channel. From the numbered candidates choose the ONE most video-worthy item for the audience.
Prefer: genuinely new, useful, surprising, easy to explain in under a minute. Avoid: duplicates of earlier videos, pure politics/crime, paywalled or login-only pages.
{kind_rule}
Answer ONLY with JSON: {{"index": <number>, "angle": "<one sentence: the hook/angle of the video>", "why": "<short reason>"}}"""
KIND_RULES = {
    "screen": "The video is a SCREEN DEMO in a real browser: the chosen item MUST have a public web page that can be opened and explored without logging in (a GitHub repo page, a model page, a tool website). Do not choose paywalled news sites.",
    "animation": "The video is an ANIMATED EXPLAINER: any newsworthy item works; choose the one that is easiest to explain simply.",
}


def pick(cands, genre, kind, avoid, complete_fn=None, notify=print):
    """-> candidate dict plus 'angle'. Gemini chooses; without Gemini the first fresh candidate is used."""
    fresh = [c for c in cands if not is_avoided(c, avoid)]
    if not fresh:
        fresh = cands
    if not fresh:
        raise RuntimeError("no fresh topics found for this genre right now")
    top = fresh[:14]
    if complete_fn:
        lst = "\n".join(f"{i}. {c['title']} | {c['url']} | {c['summary'][:160]} | via {c['source']}" for i, c in enumerate(top))
        av = "\n".join(f"- {a.get('title')}" for a in (avoid or [])[:15])
        try:
            raw = complete_fn(PICK_SYSTEM.format(kind_rule=KIND_RULES.get(kind, KIND_RULES["screen"])),
                              f"Genre: {genre.get('label')} - {genre.get('desc')}\nAlready covered (do NOT repeat):\n{av or '(none)'}\n\nCandidates:\n{lst}")
            m = re.search(r"\{.*\}", raw, re.S)
            j = json.loads(m.group(0))
            c = dict(top[int(j["index"])])
            c["angle"] = str(j.get("angle") or "")[:240]
            return c
        except Exception as e:
            notify(f"(topic choice fell back to the first item: {type(e).__name__})")
    c = dict(top[0])
    if kind == "screen":                                          # prefer pages that are easy to demo
        c = dict(next((x for x in top if re.search(r"github\.com|huggingface\.co", x["url"])), top[0]))
    c["angle"] = ""
    return c


def make_idea(c, kind, notes=""):
    base = f"{c['title']}. {c['summary']}".strip()
    angle = f" Angle for the video: {c['angle']}" if c.get("angle") else ""
    extra = f"\n\nSOURCE NOTES (facts you may use; do not invent other numbers or claims):\n{notes}" if notes else ""
    if kind == "animation":
        return f"Explain this to a general audience in a short animated explainer: {base} (source: {c['url']}).{angle}{extra}"
    return (f"Make a screen demo video about: {base}. The video MUST start by opening {c['url']} and then explore what is really on that page "
            f"(scroll to the important parts, point at the key features, show how it is used).{angle}{extra}")


def pick_ranked(cands, genre, kind, avoid, complete_fn=None, notify=print, n=5):
    """The chosen topic first, then the other fresh candidates (used one after another when a site blocks the robot)."""
    first = pick(cands, genre, kind, avoid, complete_fn, notify)
    rest = [dict(c, angle="") for c in cands if not is_avoided(c, avoid) and c["url"] != first["url"]]
    if kind == "screen":                                          # easy-to-demo pages first
        rest.sort(key=lambda c: 0 if re.search(r"github\.com|huggingface\.co", c["url"]) else 1)
    return [first] + rest[:n - 1]


def research_ranked(genre, avoid, kind, complete_fn=None, search_fn=None, notify=print, fetchers=None):
    cands = gather(genre, fetchers, notify)
    if genre.get("custom") and search_fn and len(cands) < 5:
        try:
            cands += [c for c in search_candidates(genre, avoid, search_fn) if c["url"]]
        except Exception as e:
            notify(f"(search grounding unavailable: {type(e).__name__})")
    return pick_ranked(cands, genre, kind, avoid, complete_fn, notify)


# ----- source notes: real facts for the script/storyboard (so the AI does not guess) ---------------------------------------
def strip_markdown(t):
    t = re.sub(r"(?s)^---.*?---\s*", "", t or "")                          # yaml front matter (Hugging Face cards)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)                               # images / badges
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)                         # links -> text
    t = re.sub(r"```.*?```", lambda m: " ".join(m.group(0).split()[:25]), t, flags=re.S)
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"[*_`>|]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def html_to_text(h):
    import html as _h
    h = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header).*?</\1>", " ", h or "")
    h = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", ". ", h)
    return re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def fetch_notes(c, getter=None, limit=2400):
    """Facts about the chosen item: GitHub repo meta + README, Hugging Face model card, or the page's own text. Failures give ''."""
    import os
    get = getter or _get
    url = c.get("url", "")
    try:
        m = re.match(r"https://github\.com/([^/]+)/([^/#?]+)", url)
        if m:
            h = {"Accept": "application/vnd.github+json"}
            tok = os.environ.get("GH_API_TOKEN") or os.environ.get("GITHUB_TOKEN")
            if tok:
                h["Authorization"] = f"Bearer {tok}"
            meta = json.loads(get(f"https://api.github.com/repos/{m.group(1)}/{m.group(2)}", h))
            lic = (meta.get("license") or {}).get("spdx_id")
            head = (f"Repository {meta.get('full_name')}: {meta.get('description')}. Stars {meta.get('stargazers_count')}, forks {meta.get('forks_count')}, "
                    f"language {meta.get('language')}, license {lic}, topics {', '.join(meta.get('topics') or [])}, created {str(meta.get('created_at'))[:10]}, last push {str(meta.get('pushed_at'))[:10]}.")
            try:
                rd = get(f"https://api.github.com/repos/{m.group(1)}/{m.group(2)}/readme", {**h, "Accept": "application/vnd.github.raw+json"})
            except Exception:
                rd = ""
            return (head + "\nREADME: " + strip_markdown(rd))[:limit]
        m = re.match(r"https://huggingface\.co/([^/]+/[^/#?]+)", url)
        if m:
            card = get(f"https://huggingface.co/{m.group(1)}/raw/main/README.md")
            return (f"Model {m.group(1)}. " + strip_markdown(card))[:limit]
        txt = html_to_text(get(url))
        return txt[:limit] if len(txt) > 200 else ""
    except Exception:
        return ""


def research(genre, avoid, kind, complete_fn=None, search_fn=None, notify=print, fetchers=None):
    """-> (chosen candidate, idea text)."""
    cands = gather(genre, fetchers, notify)
    if genre.get("custom") and search_fn and len(cands) < 5:
        try:
            cands += [c for c in search_candidates(genre, avoid, search_fn) if c["url"]]
        except Exception as e:
            notify(f"(search grounding unavailable: {type(e).__name__})")
    chosen = pick(cands, genre, kind, avoid, complete_fn, notify)
    return chosen, make_idea(chosen, kind)


def search_candidates(genre, avoid, search_fn):
    """Gemini + Google Search grounding: fresh pages for a custom genre. search_fn(system, user) -> text."""
    av = "; ".join(a.get("title", "") for a in (avoid or [])[:10])
    raw = search_fn("Find 8 FRESH web pages (published or updated in the last 14 days) about the topic. Reply with ONLY a JSON list: "
                    '[{"title":"","url":"https://...","summary":"one sentence"}]. Real, working, public URLs only.',
                    f"Topic: {genre.get('label')} - {genre.get('desc')}. Do not include: {av or 'nothing'}")
    m = re.search(r"\[.*\]", raw, re.S)
    return [_item(x.get("title"), x.get("url"), x.get("summary"), "Google Search", 0) for x in json.loads(m.group(0)) if isinstance(x, dict)]


def resolve_genre(g):
    """The genre object from the bot ({key,label,desc,custom}) + the sources of a built-in genre."""
    g = dict(g or {})
    base = DEFAULT_GENRES.get(g.get("key"), {})
    out = {**base, **{k: v for k, v in g.items() if v not in (None, "")}}
    if g.get("custom"):
        out["sources"] = []
        out["custom"] = True
    out.setdefault("sources", ["hn_front"])
    out.setdefault("label", g.get("key", "tech"))
    out.setdefault("desc", out["label"])
    return out
