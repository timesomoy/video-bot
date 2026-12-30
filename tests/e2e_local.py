"""Manual end-to-end scenarios against the local test site (needs the test server on 127.0.0.1:8099, a virtual display optional).
   python tests/e2e_local.py A     feature behind a login: rehearsal signs up, recording starts logged in
   python tests/e2e_local.py B     first page is a captcha: rehearsal reports it, Gemini (mocked) rewrites the script"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(AUTOVIDEO_ALLOW_LOCAL="1", AUTOVIDEO_FAKE_TTS="1", GEMINI_API_KEY="fake-key-for-test")
import avx_mail, avx_gemini, avx_job

class FakeMail(avx_mail.TempMail):
    def create(self):
        if not self.address:
            self.address, self.password, self.token = "demo123@mail.example", "Pw123456!Aa", "T"
        return self.address
    def wait_message(self, timeout=90, poll=3.0):
        return {"subject": "Confirm your email", "text": "", "html": "", "from": "x", "link": "http://127.0.0.1:8099/verify.html", "code": None}
avx_mail.TempMail = FakeMail

GOOD = """Video: Remove a photo background
Title: Remove backgrounds free
Tag: Photo tips
[goto http://127.0.0.1:8099/app.html] || Here is a free tool that can remove the background from any photo in seconds.
[upload Upload photo] || Click Upload photo and choose any picture from your device.
[waitfor Download | 20] || Wait a moment and the Download result button appears.
[click Download result] || Press Download result to save your new image.
|| That's all, try it yourself today."""
scenario = sys.argv[1] if len(sys.argv) > 1 else "A"
calls = {"n": 0}
def fake_complete(system, user, **kw):
    calls["n"] += 1
    if "JSON" in system:
        raise RuntimeError("editor skipped in this test")
    if "REVISION" in system or "PREP REPORT" in user:
        print("  >> revision requested; report given to the writer:\n" + user[user.index("PREP REPORT"):][:600])
        return GOOD
    if scenario == "B":
        return GOOD.replace("app.html", "blocked.html")
    return GOOD
avx_gemini.complete = fake_complete
payload = {"id": "t", "mode": "idea", "text": "show how to remove a photo background for free", "local_files": [], "keep_dir": f"/tmp/out_e2e_{scenario}",
           "options": {"template": "clean-light", "depth": 2, "outputs": ["vertical"], "captions": "pill"}}
ok = avx_job.run_payload(payload)
print("RESULT", "OK" if ok else "FAILED", "| gemini calls:", calls["n"])
