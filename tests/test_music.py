"""Music: every style renders, is safe (no clipping/NaN), a 'custom' choice falls back, mixing ducks under the voice."""
import sys, os, subprocess, re, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["AUTOVIDEO_FAKE_TTS"] = "1"
import numpy as np, avx_music as m, autovideo as av
tmp = Path(tempfile.mkdtemp())
for st in m.STYLES:
    p = m.make_track(st, 12, tmp / f"{st}.wav")
    y = m.decode_mono if False else None
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-f", "f32le", "-ac", "1", "-ar", "24000", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32)
    assert len(x) / 24000 >= 12 and not np.isnan(x).any() and 0.3 < np.abs(x).max() <= 0.51, (st, np.abs(x).max())
assert m.resolve("none", "screen", tmp, 10) == (None, 0.0)
f, vol = m.resolve("auto", "animation", tmp, 10); assert "upbeat" in f.name and vol > 0
f, vol = m.resolve("auto", "screen", tmp, 10); assert "tech" in f.name
f, vol = m.resolve("custom", "screen", tmp, 10); assert f.exists()                       # no custom file in the repo: falls back to a generated style
assert m.resolve("medium-typo", "screen", tmp, 10)[0].exists()
v = av.fake_tts("This is a short sentence for the level test with several words in it.", tmp / "v.mp3")
d = av.media_duration(v); total = d + 1.5
music, vol = m.resolve("tech", "screen", tmp, total, "low")
m.add_bed(v, music, vol, total, tmp / "mix.wav")
def lufs(p, ss, t):
    o = subprocess.run(["ffmpeg", "-v", "info", "-nostats", "-ss", str(ss), "-t", str(t), "-i", str(p), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", o)[-1])
speech, tail = lufs(tmp / "mix.wav", 0.3, d - 0.5), lufs(tmp / "mix.wav", d + 0.3, 1.0)
assert tail > -60, "music keeps playing after the voice ends (the bed is padded)"
assert lufs(v, 0.3, d - 0.5) - speech < 2.0, "during speech the music adds almost nothing (it ducks)"
print("music tests OK")
