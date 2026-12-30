"""python tests/rich_demo.py  -> stills of every new visual type (offline; serves testsite/ for the screenshot row)."""
import sys, os, json, threading, functools, http.server, shutil, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["AUTOVIDEO_FAKE_TTS"] = "1"; os.environ["AUTOVIDEO_ALLOW_LOCAL"] = "1"
import autovideo as av, avx_motion as m, avx_motion_html as mh
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8765), functools.partial(Q, directory=str(ROOT / "testsite")))
threading.Thread(target=srv.serve_forever, daemon=True).start()
sb = m.validate_storyboard(json.loads((ROOT / "examples" / "storyboard_rich.json").read_text()))
work = Path(tempfile.gettempdir()) / "rich_demo"; shutil.rmtree(work, ignore_errors=True); h = work / "motion"; (h / "fonts").mkdir(parents=True)
print("captured", m.capture_shots(av, sb, h)); m.enrich_storyboard(sb)
plan = {"scenes": [{"say": s["say"]} for s in sb["scenes"]]}
files = av.make_voice(work, plan["scenes"], av.resolve_voice(plan, None, 2))
timing, total = m.build_timing(av, sb, files, [av.media_duration(f) for f in files])
doc, _ = mh.build_html(sb, timing, sb["theme"])
for f in ("Inter-ExtraBold.otf", "Poppins-Bold.ttf", "Lora-Variable.ttf"):
    shutil.copy(ROOT / "fonts" / f, h / "fonts" / f)
(h / "index.html").write_text(doc, encoding="utf-8")
pick = {round(t["t0"] + (t["t1"] - t["t0"]) * 0.82, 2): work / f"still_{i}.png" for i, t in enumerate(timing)}
m.render_frames(av, h / "index.html", total, None, None, scale=2, stills=pick)
srv.shutdown()
print("total", round(total, 1), "stills in", work)
