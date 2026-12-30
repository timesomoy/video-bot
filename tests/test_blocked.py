"""Blocked websites: detection (no false alarms), automatic fallback to the next topic, notice + preview for custom prompts, refund flag."""
import os, sys, json, tempfile, types
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DISPLAY"] = ":0"                       # keeps the sandbox from starting its own virtual screen in this test
import avx_prep as pr, avx_job, avx_research as rs

class Page:
    def __init__(self, body, title="", frames=""):
        self.b, self.t, self.f = body, title, frames
    def evaluate(self, js, *a):
        return self.b if "innerText" in js else self.f
    def title(self): return self.t

lorem = "This article explains how websites work and why a CAPTCHA is sometimes shown to visitors. " * 80
cases = [
    ("cloudflare challenge", Page("Just a moment...\nChecking your browser before accessing the site.", "Just a moment...", "https://challenges.cloudflare.com/x"), True),
    ("verify human wall", Page("Verify you are human\nwww.example.com needs to review the security of your connection", "Security check", ""), True),
    ("access denied", Page("Access Denied\nYou don't have permission to access this server. Reference #18.2f3a", "Access Denied", ""), True),
    ("sorry blocked", Page("Sorry, you have been blocked\nYou are unable to access example.com", "Attention Required! | Cloudflare", ""), True),
    ("parked", Page("This domain is for sale. Buy this domain today.", "example.com", ""), True),
    ("normal long page that mentions captcha", Page(lorem, "How websites work", ""), False),
    ("normal page with a recaptcha-free footer", Page("Welcome to our product. " * 60 + " Privacy security check list for admins.", "Product", ""), False),
]
for name, page, bad in cases:
    got = [b for b in pr.detect_blockers(page) if ("captcha" in b or "refuses" in b or "parked" in b)]
    assert bool(got) == bad, (name, got)

# ---- job level: fake research + fake runner (no browser, no network) ----
cands = [{"title": f"Item {c}", "url": f"https://{c}.example/{c}", "summary": "", "source": "x", "score": 1, "angle": ""} for c in "abcde"]
rs.research_ranked = lambda *a, **k: cands
rs.fetch_notes = lambda c, **k: "notes"
tmp = Path(tempfile.mkdtemp())
(tmp / "v.mp4").write_bytes(b"x" * 100); (tmp / "t.txt").write_text("t")
def fake_job():
    return types.SimpleNamespace(outs={"vertical": tmp / "v.mp4"}, transcript=tmp / "t.txt")
pv = tmp / "blocked.jpg"; pv.write_bytes(b"jpeg")
calls = []
def runner(blocked_hosts):
    def run(av, payload, opts, text, status, sb):
        calls.append(text)
        for h in blocked_hosts:
            if h in text:
                raise pr.SiteBlocked(h + ".example", "a human-verification (captcha) challenge is shown", pv)
        return fake_job()
    return run
for k in ("TELEGRAM_BOT_TOKEN",): os.environ.pop(k, None)

# 1. auto topic: the first two sources block the robot -> the third one is used and the job SUCCEEDS
avx_job.KIND_RUNNERS["screen"] = runner(["https://a.example", "https://b.example"])
payload = {"mode": "auto", "genre": {"key": "github-repo", "label": "GitHub", "desc": "x"}, "text": "", "options": {"kind": "screen"}, "keep_dir": str(tmp / "out1")}
assert avx_job.run_payload(payload) is True
assert len(calls) == 3 and "https://c.example/c" in calls[-1] and (tmp / "out1" / "v.mp4").exists() and not payload.get("_refund")

# 2. auto topic: every source blocks -> handled notice (True), refund requested, nothing delivered
calls.clear()
avx_job.KIND_RUNNERS["screen"] = runner(["a.example", "b.example", "c.example", "d.example", "e.example"])
payload = {"mode": "auto", "genre": {"key": "github-repo", "label": "GitHub", "desc": "x"}, "text": "", "options": {"kind": "screen"}, "keep_dir": str(tmp / "out2")}
assert avx_job.run_payload(payload) is True and payload.get("_refund") is True and len(calls) == 4 and not (tmp / "out2").exists()

# 3. a prompt written by the member: ONE attempt, notice (no fallback to other sites), refund requested
calls.clear()
avx_job.KIND_RUNNERS["screen"] = runner(["blocked.example"])
payload = {"mode": "idea", "text": "show me the tool at https://blocked.example/app", "options": {"kind": "screen"}, "keep_dir": str(tmp / "out3")}
assert avx_job.run_payload(payload) is True and len(calls) == 1 and payload.get("_refund") is True

# 4. other failures are errors (False) and also refund
def boom(av, payload, opts, text, status, sb): raise RuntimeError("Gemini could not write the script")
avx_job.KIND_RUNNERS["screen"] = boom
payload = {"mode": "idea", "text": "an idea long enough", "options": {"kind": "screen"}}
assert avx_job.run_payload(payload) is False and payload.get("_refund") is True
print("blocked-site tests OK")
