"""Research parsers (fixtures), selection, avoid-list, idea text. No network."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avx_research as r, avx_gemini as g

hn = {"hits": [{"title": "Show HN: Tiny SQL tool", "url": "https://tinysql.dev", "points": 210, "objectID": "1"}, {"title": "Ask HN: x", "url": None, "points": 5, "objectID": "2"}, {"title": None, "objectID": "3"}]}
items = r.parse_hn(hn)
assert [i["url"] for i in items] == ["https://tinysql.dev", "https://news.ycombinator.com/item?id=2"] and items[0]["score"] == 210
gh = {"items": [{"full_name": "a/b", "description": "fast thing", "html_url": "https://github.com/a/b", "stargazers_count": 900, "language": "Rust", "topics": ["cli"]}]}
gi = r.parse_github(gh)[0]
assert gi["url"] == "https://github.com/a/b" and "Stars: 900" in gi["summary"] and gi["title"].startswith("a/b")
hf = [{"id": "org/model-x", "pipeline_tag": "text-to-image", "likes": 50, "downloads": 1000}, {"nope": 1}]
assert r.parse_hf(hf)[0]["url"] == "https://huggingface.co/org/model-x" and len(r.parse_hf(hf)) == 1
rss = '<rss><channel><item><title>News one</title><link>https://x.com/1</link><description>&lt;p&gt;Hello&lt;/p&gt;</description></item></channel></rss>'
atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Tool two</title><link href="https://ph.com/2"/><summary>nice tool</summary></entry></feed>'
assert r.parse_feed(rss, "V")[0]["summary"] == "Hello" and r.parse_feed(atom, "PH")[0]["url"] == "https://ph.com/2" and r.parse_feed("not xml", "x") == []

genre = {"label": "🧰 New GitHub repos", "desc": "new repos", "sources": ["a", "b"]}
fetchers = {"a": lambda: [r._item("Old thing", "https://old.com", "", "A"), r._item("Fresh", "https://fresh.com", "", "A")], "b": lambda: (_ for _ in ()).throw(RuntimeError("down"))}
notes = []
cands = r.gather(genre, fetchers, notes.append)
assert len(cands) == 2 and any("unavailable" in n for n in notes)            # a failing source does not break the research
avoid = [{"title": "Old thing", "url": "https://old.com"}]
c = r.pick(cands, genre, "screen", avoid)                                   # no Gemini: first FRESH one
assert c["url"] == "https://fresh.com"
# Gemini chooses index 1 and gives an angle; malformed answers fall back
c2 = r.pick(cands + [r._item("Third", "https://third.com")], genre, "screen", [], lambda s, u: 'Sure! {"index": 2, "angle": "The hook", "why": "x"}')
assert c2["url"] == "https://third.com" and c2["angle"] == "The hook"
c3 = r.pick(cands, genre, "screen", [], lambda s, u: "no json at all")
assert c3["url"] == "https://old.com"
# idea text carries the URL for screen demos, and is an explainer brief for animations
assert "MUST start by opening https://fresh.com" in r.make_idea(c, "screen") and "animated explainer" in r.make_idea(c, "animation")
# custom genre: grounded search candidates are parsed
search = lambda s, u: 'Here: [{"title":"Theme site","url":"https://themes.example","summary":"free prompts"}]'
sc = r.search_candidates({"label": "web-theme", "desc": "free website theme prompts"}, [], search)
assert sc[0]["url"] == "https://themes.example"
chosen, idea = r.research({"label": "web-theme", "desc": "free website theme prompts websites", "custom": True, "sources": []}, [], "screen", None, search, fetchers={"hn_search": lambda q: []})
assert chosen["url"] == "https://themes.example" and "themes.example" in idea
# the grounded call sends the google_search tool and the key only in a header
seen = {}
def fake_post(url, body, key, timeout=90):
    seen["body"], seen["url"] = body, url
    return {"candidates": [{"content": {"parts": [{"text": "[]"}]}}]}
import os
os.environ["GEMINI_API_KEY"] = "K"
assert g.search("s", "u", post=fake_post) == "[]" and seen["body"]["tools"] == [{"google_search": {}}] and "K" not in seen["url"]
g1 = r.resolve_genre({"key": "github-repo", "label": "x", "desc": "y", "custom": False})
assert g1["sources"] == ["github_new"] and not g1.get("custom")
g2 = r.resolve_genre({"key": "web-theme", "label": "🏷 web-theme", "desc": "free website theme prompts", "custom": True})
assert g2["sources"] == [] and g2["custom"] and g2["desc"] == "free website theme prompts"
assert r.resolve_genre(None)["sources"] == ["hn_front"]
print("research tests OK")

# ---- v6.2: ranked candidates, source notes ----
import avx_research as r2
cs = [r2._item("Plain news", "https://news.example/a"), r2._item("Repo x", "https://github.com/o/x"), r2._item("Third", "https://third.example")]
rk = r2.pick_ranked(cs, {"label": "g", "desc": "d"}, "screen", [], None)
assert rk[0]["url"] == "https://github.com/o/x" and len(rk) == 3 and rk[1]["angle"] == ""          # screen demos prefer pages that are easy to show
assert "SOURCE NOTES" in r2.make_idea(rk[0], "screen", "facts here") and "SOURCE NOTES" not in r2.make_idea(rk[0], "screen")
meta = json.dumps({"full_name": "o/x", "description": "fast tool", "stargazers_count": 6753, "forks_count": 90, "language": "Rust", "license": {"spdx_id": "MIT"}, "topics": ["cli", "ai"], "created_at": "2026-11-01T00:00:00Z", "pushed_at": "2026-12-20T00:00:00Z"})
readme = "# X\n![badge](https://img)\n[Docs](https://d) are **great**.\n```bash\ncargo install x\n```\n"
def getter(url, headers=None):
    if url.endswith("/readme"): return readme
    if "api.github.com/repos/o/x" in url: return meta
    raise RuntimeError("no network")
notes = r2.fetch_notes({"url": "https://github.com/o/x"}, getter)
assert "Stars 6753" in notes and "license MIT" in notes and "Docs are great" in notes and "![" not in notes and "https://img" not in notes
assert r2.fetch_notes({"url": "https://nowhere.example"}, getter) == ""                                  # failures never break the job
assert "Model org/m" in r2.fetch_notes({"url": "https://huggingface.co/org/m"}, lambda u, h=None: "---\nlicense: mit\n---\n# M\nA model.")
assert r2.html_to_text("<script>x()</script><p>Hello <b>there</b></p><footer>no</footer>") == "Hello there ."
print("research v6.2 tests OK")
