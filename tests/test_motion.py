"""Animation mode: storyboard validation, word mapping, captions, and that the generated page runs without JS errors."""
import json, sys, os, shutil, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["AUTOVIDEO_FAKE_TTS"] = "1"
import avx_motion as m, avx_motion_html as mh

# messy AI answers are repaired
raw = '```json\n{"title":"T","scenes":[{"type":"weird","say":"Hello there friend","title":"ONE LINE"},{"type":"step","say":"Second one","title":["A *b*"],"window":{"url":"x.com","rows":[{"kind":"bogus"},{"kind":"input","text":"hi","button":"GO"},{"kind":"status","text":"OK","bar":"70"}]}},{"type":"recap","say":"Done","items":["a","b"],"cta":"GO"},{"say":""}]}\n```'
sb = m.validate_storyboard(m.parse_json_loose(raw))
assert [s["type"] for s in sb["scenes"]] == ["step", "step", "recap"], sb["scenes"]
assert sb["scenes"][0]["num"] == 1 and sb["scenes"][1]["num"] == 2
assert [r["kind"] for r in sb["scenes"][1]["window"]["rows"]] == ["input", "status"] and sb["scenes"][1]["window"]["rows"][1]["bar"] == 70
for bad in ({}, {"scenes": []}, {"scenes": [{"say": "only one"}]}):
    try:
        m.validate_storyboard(bad); raise SystemExit("should fail")
    except ValueError:
        pass
# a fake model: first answer invalid, second valid
answers = iter(["sorry, here is some prose", json.dumps(json.loads((ROOT / "examples/storyboard_sample.json").read_text()))])
sb2 = m.generate_storyboard("website checklist", language="english", complete_fn=lambda s, u, **k: next(answers))
assert len(sb2["scenes"]) == 7
assert "DEVANAGARI" in m.build_system("hindi") and "Latin letters" in m.build_system("hindi") and "Bengali" in m.build_system("bangla")
# Bangla written as Latin "Banglish" is rejected and the model is told exactly why; the Bengali answer is then accepted
banglish = json.dumps({"title": "T", "scenes": [{"type": "step", "say": "scroll theke ki dekhben apnara kore", "title": ["DECISION Fatigue"]}] * 3})
bengali = json.dumps({"title": "T", "scenes": [{"type": "hook", "say": "আজ আমরা দেখব একটা দারুণ টুল। এটা একদম ফ্রি।", "title": ["দারুণ টুল"]},
    {"type": "step", "say": "প্রথমে ওয়েবসাইটে যান। তারপর বাটনে ক্লিক করুন।", "title": ["ধাপ এক"]}, {"type": "recap", "say": "এই ছিল পুরো তালিকা। ফলো করুন।", "title": ["তালিকা"]}]})
seen_prompts = []
ans2 = iter([banglish, bengali])
def fake2(sys_, user_, **k):
    seen_prompts.append(user_); return next(ans2)
sbb = m.generate_storyboard("tool", language="bangla", complete_fn=fake2)
assert len(seen_prompts) == 2 and "Banglish" in seen_prompts[1] and m.language_problem(sbb, "bangla") is None
assert all(sc.get("window") or sc["type"] in ("recap",) for sc in sbb["scenes"])                # no empty scenes
assert len(sbb["scenes"][-1]["items"]) >= 3
# a blank compare is turned into a checklist, blank recap gets items
blank = m.validate_storyboard({"title": "T", "scenes": [{"type": "hook", "say": "One two three. Four five six.", "title": ["A"]}, {"type": "compare", "say": "Before it was hard. Now it is easy and quick.", "title": ["B"]}, {"type": "recap", "say": "That is all. Follow for more.", "title": ["C"]}]})
assert blank["scenes"][1]["type"] == "step" and blank["scenes"][1]["window"]["rows"] and len(blank["scenes"][2]["items"]) >= 2
# show-word mapping keeps timing, also when counts differ
words = [("a", 0, 1), ("b", 1, 2), ("c", 2, 3)]
assert [w[0] for w in m.map_show_words(words, "x y z")] == ["x", "y", "z"]
spread = m.map_show_words(words, "one two")
assert len(spread) == 2 and spread[0][1] == 0 and abs(spread[-1][2] - 3) < 1e-6
# caption pages keep every word in order and respect the one-line budget
ws = [f"word{i}" for i in range(23)]
pages = mh.caption_pages(ws, [(i * 0.3, i * 0.3 + 0.25) for i in range(23)])
flat = [w for p in pages for w in p["w"]]
assert flat == ws and all(sum(len(x) + 1 for x in p["w"]) <= 26 for p in pages)
# the page runs without JS errors at many times (needs a Chrome/Chromium; skipped if none)
try:
    import autovideo as av
    exe = av.find_browser()
except Exception:
    exe = None
if exe:
    from playwright.sync_api import sync_playwright
    work = Path(tempfile.mkdtemp())
    (work / "fonts").mkdir()
    for f in ("Inter-ExtraBold.otf", "Poppins-Bold.ttf", "Lora-Variable.ttf"):
        shutil.copy(ROOT / "fonts" / f, work / "fonts" / f)
    plan_like = {"scenes": [{"say": s["say"]} for s in sb2["scenes"]]}
    files = av.make_voice(work, plan_like["scenes"], av.resolve_voice(plan_like, None, 0))
    durs = [av.media_duration(f) for f in files]
    timing, total = m.build_timing(av, sb2, files, durs)
    for theme in mh.THEMES:
        doc, scene_docs = mh.build_html(sb2, timing, theme)
        (work / "index.html").write_text(doc, encoding="utf-8")
        errs = []
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=exe, headless=True, args=["--no-sandbox"])
            pg = b.new_page(viewport={"width": 360, "height": 640})
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto((work / "index.html").as_uri())
            for k in range(0, int(total * 4), 3):
                pg.evaluate("t => seek(t)", k / 4)
            b.close()
        assert not errs, (theme, errs[:2])
    print("motion page: no JS errors in", len(mh.THEMES), "themes")
else:
    print("(no browser found: page test skipped)")
print("motion tests OK")
