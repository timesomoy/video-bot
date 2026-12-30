"""Smoothness probe: records a scroll/point/hover heavy scene with the real director on a LOCAL page, then measures
   - scroll steps per frame in the raw capture (phase correlation)   - pointer telemetry gaps / jumps
   - camera zoom/centre jerk after the render's camera logic        run: DISPLAY=:77 python tests/smooth_probe.py [label]"""
import sys, os, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(AUTOVIDEO_ALLOW_LOCAL="1", AUTOVIDEO_FAKE_TTS="1")
import numpy as np, cv2
import autovideo as av
label = sys.argv[1] if len(sys.argv) > 1 else "probe"
plan = {"title": "probe", "scenes": [
    {"say": "How a URL works. First look at the network protocol and the domain address of the server.", "do": [{"goto": "http://127.0.0.1:8099/long.html"}]},
    {"say": "Now scroll down through the second level domain and the top level domain sections slowly.", "do": [{"scroll": 700}]},
    {"say": "Keep scrolling to the file path, the search engine optimization part and the dynamic parameters.", "do": [{"scroll": 800}]},
    {"say": "Then back up again to the session tokens and the caching headers.", "do": [{"scroll": -500}]},
]}
work = Path("/tmp/probe_" + label); work.mkdir(exist_ok=True)
class J: pass
job = av.Job("probe", brief_text=""); job.work = work
voice = av.prepare_voice(job, plan) if False else None
from avx_director import perform_sync
plan_like = {"scenes": [{"say": s["say"]} for s in plan["scenes"]]}
files = av.make_voice(work, plan_like["scenes"], av.resolve_voice(plan_like, None, 0))
durs = [av.media_duration(f) for f in files]
voice = {"files": files, "durs": durs, "words": [av.load_words(f, sc["say"], d) for f, sc, d in zip(files, plan["scenes"], durs)]}
with av.Session() as s:
    rec = av.Recorder(s.region, work / "raw.mp4"); rec.start()
    try:
        data = perform_sync(av, s, rec, plan, voice)
    finally:
        rec.stop()
data["capture"] = dict(getattr(rec, "stats", {}))
(work / "session.json").write_text(json.dumps(data, default=float))
print("recorded", round(data["total"], 1), "s; capture", data["capture"])

# ---- 1. scroll smoothness in the raw capture
cap = cv2.VideoCapture(str(work / "raw.mp4")); prev = None; dy = []
while True:
    ok, f = cap.read()
    if not ok: break
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)[130:700, 200:1100].astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 1.2)
    if prev is not None:
        sh, resp = cv2.phaseCorrelate(prev, g)
        dy.append(sh[1] if resp > 0.05 else 0.0)
    prev = g
dy = np.array(dy)
moving = np.abs(dy) > 1.0
steps = np.abs(dy[moving])
print(f"SCROLL: {moving.sum()} moving frames; per-frame step px: median {np.median(steps):.1f}, p90 {np.percentile(steps,90):.1f}, max {steps.max():.1f}")
acc = np.abs(np.diff(dy))[moving[1:]]
print(f"SCROLL jerk (change of step between frames): median {np.median(acc):.1f}, p90 {np.percentile(acc,90):.1f}  (smooth scroll: small; choppy: large)")
# ---- 2. pointer telemetry
cur = np.array(data["cursor"], float)
dt = np.diff(cur[:, 0])
print(f"POINTER: {len(cur)} samples; dt median {np.median(dt)*1000:.0f} ms, p99 {np.percentile(dt,99)*1000:.0f} ms, max {dt.max()*1000:.0f} ms")
t_src = np.arange(int(data["total"] * 30)) / 30.0
cx, cy, down, _ = av.cursor_arrays(data["cursor"], t_src)
step = np.hypot(np.diff(cx), np.diff(cy))
print(f"POINTER per-frame movement px: median {np.median(step):.1f}, p99 {np.percentile(step,99):.1f}, max {step.max():.1f}; frames moving >120px: {(step>120).sum()}")
# ---- 3. camera (the real render logic)
sw, sh = av.video_size(work / "raw.mp4")
ev = [(tt, x, y, k) for tt, x, y, k in data["events"]]
n = len(t_src)
if hasattr(av, "camera_zoom_track"):
    z = av.camera_zoom_track(ev, n)
else:
    zoom_ev = [(tt, x, y) for tt, x, y, k in ev if k in ("click", "type", "look")]
    kf = av.build_camera(zoom_ev, sw, sh); times = [k[0] for k in kf]
    z = np.array([av.camera_at(kf, times, k / 30.0)[0] for k in range(n)])
za = np.maximum(z, 1.0) * 1.15
try:
    cam, bw, bh = av.camera_path(za, cx, cy, sw, sh, 960 / 640, cx, cy)
except TypeError:
    cam, bw, bh = av.camera_path(za, cx, cy, sw, sh, 960 / 640)
half = np.stack([bw / za, bh / za], 1) / 2
inside = (np.abs(np.stack([cx, cy], 1) - cam) <= half).all(1)
central = (np.abs(np.stack([cx, cy], 1) - cam) <= half * 0.78).all(1)
dz = np.abs(np.diff(z)); dc = np.hypot(*np.diff(cam, axis=0).T)
print(f"CAMERA events {len(ev)}; zoom {z.min():.2f}-{z.max():.2f}; zoom change/frame: max {dz.max():.4f}, frames >0.01: {(dz>0.01).sum()}; centre step px/frame: p99 {np.percentile(dc,99):.1f}, max {dc.max():.1f}, frames >6px: {(dc>6).sum()}")
print(f"CAMERA keeps the pointer visible in {inside.mean()*100:.1f}% of frames (central 78%: {central.mean()*100:.1f}%)")
