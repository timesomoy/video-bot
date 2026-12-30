"""Cue sheets for the voice-first director, and the prep helpers (no browser needed)."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avx_director as d, avx_prep as pr

words = [(w, i * 0.4, 0.35) for i, w in enumerate("First open the Upload photo button then wait for the Download link and press it today".split())]
D = words[-1][1] + 0.4
acts = [{"upload": ["Upload photo", ""]}, {"click": "Download"}]
beats = d.make_beats(acts, words, D)
ts = [b["t"] for b in beats]
assert ts == sorted(ts), ts
acts_b = [b for b in beats if b["kind"] == "act"]
assert [list(b["a"])[0] for b in acts_b] == ["upload", "click"]
up_anchor = next(w[1] for w in words if w[0] == "Upload")
assert abs(acts_b[0]["anchor"] - up_anchor) < 0.5 or acts_b[0]["anchor"] >= up_anchor, "upload lands on the word 'Upload'/'photo'"
dl_anchor = next(w[1] for w in words if w[0] == "Download")
assert acts_b[1]["anchor"] >= dl_anchor - 0.01, "click lands on the word 'Download'"
# actions without any matching word are spread over the scene, never stacked at t=0
b2 = d.make_beats([{"scroll": 400}, {"scroll": 300}, {"wait": 1}], words, D)
a2 = [b["t"] for b in b2 if b["kind"] == "act"]
assert len(a2) == 3 and len(set(round(x, 1) for x in a2)) == 3
# point beats only use meaningful narration words, each at most once
pw = [b["word"] for b in beats if b["kind"] == "point"]
assert len(pw) == len(set(pw)) and not set(pw) & d.STOP
# prep helpers
plan = {"title": "T", "tag": "Tips", "meta": {"template": "neon"}, "scenes": [
    {"say": "Open it.", "do": [{"goto": "https://a.com"}]},
    {"say": "Upload.", "do": [{"upload": ["Upload photo", ""]}, {"waitfor": ["Download", 25.0]}, {"type": ["Email", "{email}"]}]}]}
text = pr.plan_to_script(plan)
assert text.startswith("Video: T") and "[waitfor Download | 25]" in text and "[type Email | {email}]" in text and "Template: neon" in text
assert pr.uses_signup(plan) and not pr.uses_signup({"scenes": [{"do": [{"click": "x"}]}]})
report = {"scenes": [{"i": 2, "results": [{"action": {"waitfor": ["Download", 25.0]}, "ok": False}, {"action": {"upload": ["Upload photo", ""]}, "ok": True}]}]}
assert pr.prune_failed(plan, report) == 1 and [list(a)[0] for a in plan["scenes"][1]["do"]] == ["upload", "type"]
rt = pr.report_text({"ok": False, "issues": ["Scene 3: click Buy failed - not found"], "notes": ["n"], "pages": {"https://a.com": {"title": "A", "texts": ["Go", "Stop"]}}, "account": {"status": "signed up before the video"}})
assert "problems found" in rt and "Scene 3" in rt and "signed up" in rt and "Go, Stop" in rt
print("director/prep tests OK")
