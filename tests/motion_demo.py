"""Offline demo of the animation mode with the fake voice.  python tests/motion_demo.py stills|video"""
import sys, os, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["AUTOVIDEO_FAKE_TTS"] = "1"
import autovideo as av, avx_motion as m, avx_motion_html as mh
mode = sys.argv[1] if len(sys.argv) > 1 else "stills"
sb = m.validate_storyboard(json.loads(Path(__file__).resolve().parent.parent.joinpath("examples/storyboard_sample.json").read_text()))
if len(sys.argv) > 2:
    sb["theme"] = sys.argv[2]
class J: pass
work = Path("/tmp/motion_demo"); work.mkdir(exist_ok=True)
plan_like = {"scenes": [{"say": s["say"]} for s in sb["scenes"]]}
vcfg = av.resolve_voice(plan_like, None, 2)
files = av.make_voice(work, plan_like["scenes"], vcfg)
durs = [av.media_duration(f) for f in files]
timing, total = m.build_timing(av, sb, files, durs)
doc, scene_docs = mh.build_html(sb, timing, sb["theme"])
h = work / "motion"; h.mkdir(exist_ok=True); (h / "fonts").mkdir(exist_ok=True)
import shutil
for f in ("Inter-ExtraBold.otf", "Poppins-Bold.ttf", "Lora-Variable.ttf"):
    shutil.copy(Path(__file__).resolve().parent.parent / "fonts" / f, h / "fonts" / f)
(h / "index.html").write_text(doc, encoding="utf-8")
print("scenes", [(round(t["t0"], 1), round(t["t1"], 1)) for t in timing], "total", round(total, 1))
if mode == "stills":
    pick = {}
    for i, t in enumerate(timing):
        pick[round(t["t0"] + min(3.2, t["D"] * 0.85) + 0.5, 2)] = work / f"still_{i}.png"
    m.render_frames(av, h / "index.html", total, None, None, scale=2, stills=pick)
    print("stills:", list(pick.values()))
