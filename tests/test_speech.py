"""Natural voice: one take cut into scenes at the right pauses, word timings, request fallbacks, classic voice as backup."""
import base64, io, json, os, sys, tempfile, wave
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("AUTOVIDEO_FAKE_TTS", None); os.environ.pop("GROQ_API_KEY", None); os.environ["GEMINI_API_KEY"] = "test-key"
import avx_speech as sp, avx_gemini

def tone(sec): t = np.arange(int(sec * sp.SR)) / sp.SR; return (0.3 * np.sin(2 * np.pi * 150 * t)).astype(np.float32)
def gap(sec): return np.zeros(int(sec * sp.SR), np.float32)
texts = ["Ever wanted this?", "Here is a much longer second line, with a comma in the middle of it.", "Try it today."]
# a take with a short pause INSIDE scene 2 (at the comma) that must not be taken for a scene break
take = np.concatenate([tone(1.1), gap(0.7), tone(2.0), gap(0.25), tone(1.6), gap(0.7), tone(0.9)])
segs = sp.split_points(take, texts)
assert len(segs) == 3 and abs(segs[1][0] - 1.8) < 0.2 and abs(segs[2][0] - 6.3) < 0.25, segs
try:
    sp.split_points(np.concatenate([tone(5.0), gap(0.5), tone(0.2), gap(0.5), tone(0.2)]), texts); raise AssertionError("bad take accepted")
except sp.SpeechError:
    pass
w = sp.words_from_pauses(take[int(segs[1][0] * sp.SR):int(segs[1][1] * sp.SR)], texts[1])
assert len(w) == len(texts[1].split()) and all(w[i][1] <= w[i + 1][1] for i in range(len(w) - 1))
m = sp.map_to_script("one two three", [("won", 0.0, 0.4), ("to", 0.5, 0.8), ("tree", 1.0, 1.5)])
assert [x[0] for x in m] == ["one", "two", "three"] and m[2][1] >= 0.75

def wav_b64(x):
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(sp.SR); f.writeframes((x * 32767).astype(np.int16).tobytes())
    return base64.b64encode(b.getvalue()).decode()
seen = []
def post(url, body, key, timeout=0):
    seen.append(url.split("/models/")[1].split(":")[0])
    if len(seen) == 1:
        e = avx_gemini.GeminiError("busy"); e.code = 429; raise e
    return {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/wav", "data": wav_b64(take)}}]}}]}
d = Path(tempfile.mkdtemp())
files = sp.synthesize(texts, "en", "male", 2, d, post=post, stt=None, log=lambda *_: None)
assert seen == sp.TTS_MODELS[:2], seen                      # busy model -> the next one (own quota)
assert all(f.exists() and json.loads(f.with_name(f.stem + ".words.json").read_text()) for f in files)

import autovideo as av
def boom(*a, **k): raise sp.SpeechError("quota")
sp.synthesize = boom
assert av.natural_voice(Path(tempfile.mkdtemp()), [{"say": "hi there"}], {"voice": "en-US-AndrewNeural", "gender": "male", "lang": "en"}, 1) is None
print("speech tests OK")
