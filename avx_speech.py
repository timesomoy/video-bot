"""
avx_speech.py - the natural voice (Gemini speech), for English, Bangla and Hindi.

WHY: the classic online voices read one sentence at a time and sound like a reader, especially in Bangla. Gemini speech is asked to
perform the WHOLE script in one take with a direction ("talk like a creator to a friend"), so the tone carries from scene to scene.
One take is also one request per video, which matters because the free speech quota is small.

    synthesize(scene_texts, lang, gender, depth, out_dir) -> [wav per scene]  (+ scene_XX.words.json) or raises SpeechError

The take is cut back into scenes at its pauses. Word timings (for subtitles and on-screen actions) come from Groq Whisper when
GROQ_API_KEY is set, otherwise from the pauses inside each scene. If anything looks wrong, SpeechError is raised and the caller
uses the classic voice instead: a video is never lost because of this.

Env: GEMINI_API_KEY, GEMINI_TTS=0 (switch off), GEMINI_TTS_MODEL, GEMINI_TTS_VOICE, GROQ_API_KEY, GROQ_STT_MODEL
"""
import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path

import numpy as np

import avx_gemini

SR = 24000
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview"]
# depth 0..3 (natural / warm / deep / very deep) picks a different VOICE instead of pitch-shifting one (shifting sounds robotic)
VOICES = {"male": ["Puck", "Achird", "Charon", "Algenib"], "female": ["Zephyr", "Achird", "Kore", "Gacrux"]}
STYLE = {
    "en": "Talk like a friendly tech creator telling a friend about something genuinely useful. Relaxed, warm, real conversation: "
          "vary your pitch and speed, stress the key word, smile on the good news, let questions sound like questions. Never sound like you are reading.",
    "bn": "Speak natural, everyday Bangladeshi Bangla (চলিত ভাষা) the way a young Dhaka creator talks to a friend: warm, lively, clear pronunciation, "
          "natural rise and fall. Say English tech words the way Bangladeshis normally say them. Never sound like you are reading a book or the news.",
    "hi": "Speak natural everyday Hindi like a friendly creator talking to a friend: warm, lively, clear, never like reading.",
}
DEPTH_HINT = {2: " Use a low, calm, grounded voice.", 3: " Use a very deep, calm, grounded voice."}


class SpeechError(RuntimeError):
    pass


def enabled():
    if os.environ.get("AUTOVIDEO_FAKE_TTS") or (os.environ.get("GEMINI_TTS") or "").strip().lower() in ("0", "off", "false", "no"):
        return False
    return avx_gemini.configured()


def voice_name(gender, depth):
    forced = (os.environ.get("GEMINI_TTS_VOICE") or "").strip()
    if forced:
        return forced
    return VOICES["female" if gender == "female" else "male"][max(0, min(3, int(depth or 0)))]


def _request_bodies(text, style, voice):
    """Newest request shape first, then the older one (preview models)."""
    yield {"contents": [{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": style}}]}],
           "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"voice": voice}}}}
    yield {"contents": [{"role": "user", "parts": [{"text": f"{style}\nRead exactly this, pausing for a full second at every blank line:\n\n{text}"}]}],
           "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}


def decode_audio(resp):
    """-> mono float32 at 24 kHz from a generateContent answer (WAV or raw 16-bit PCM)."""
    for c in resp.get("candidates") or []:
        for p in (c.get("content") or {}).get("parts") or []:
            d = p.get("inlineData") or p.get("inline_data")
            if not d or not d.get("data"):
                continue
            raw = base64.b64decode(d["data"])
            rate = SR
            if raw[:4] == b"RIFF":
                with wave.open(io.BytesIO(raw)) as w:
                    rate, ch = w.getframerate(), w.getnchannels()
                    x = np.frombuffer(w.readframes(w.getnframes()), np.int16)[::ch]
            else:
                m = re.search(r"rate=(\d+)", d.get("mimeType") or d.get("mime_type") or "")
                rate = int(m.group(1)) if m else SR
                x = np.frombuffer(raw[:len(raw) // 2 * 2], np.int16)
            x = x.astype(np.float32) / 32768.0
            if rate != SR:
                x = np.interp(np.arange(0, len(x), rate / SR), np.arange(len(x)), x).astype(np.float32)
            return x
    raise SpeechError("the speech model returned no audio")


def speak(text, lang, voice, depth, post=None, sleep=time.sleep, log=print):
    post = post or avx_gemini._post
    key = avx_gemini.get_key()
    style = STYLE.get(lang, STYLE["en"]) + DEPTH_HINT.get(int(depth or 0), "")
    models = [avx_gemini.normalize_model(os.environ["GEMINI_TTS_MODEL"])] if os.environ.get("GEMINI_TTS_MODEL") else TTS_MODELS
    errors = []
    for model in models:
        for body in _request_bodies(text, style, voice):
            try:
                x = decode_audio(post(f"{avx_gemini.BASE}/models/{model}:generateContent", body, key, timeout=240))
                log(f"    natural voice: {model} ({voice})")
                return x
            except avx_gemini.GeminiError as e:
                code = getattr(e, "code", 0)
                errors.append(f"{model}: HTTP {code}")
                if code != 400:                      # busy / not found: the next MODEL has its own quota
                    break
            except Exception as e:
                errors.append(f"{model}: {type(e).__name__}")
                break
    raise SpeechError("no speech model answered (" + ", ".join(errors)[:300] + ")")


# ------------------------------------------------------------------------------------------------------------------
# cutting one take into scenes
# ------------------------------------------------------------------------------------------------------------------
def pauses(x, min_len=0.14, sr=SR):
    """[(start_s, end_s)] of quiet stretches inside the recording."""
    hop = sr // 100
    n = len(x) // hop
    if n < 5:
        return []
    rms = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
    loud = np.percentile(rms, 90)
    quiet = rms < max(0.004, loud * 0.09)
    out, i = [], 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.01 >= min_len and i > 0 and j < n:
                out.append((i * 0.01, j * 0.01))
            i = j
        else:
            i += 1
    return out


def _weight(t):
    return max(1, len(re.sub(r"\s+", "", t))) + 3 * len(re.findall(r"[,.;:!?।…]", t))


def split_points(x, texts):
    """-> [(start_s, end_s)] per scene. Chooses the pause for every scene break that is long AND close to where it should be
    (by text length). Raises SpeechError when the result does not fit the text."""
    total = len(x) / SR
    n = len(texts)
    if n == 1:
        return [(0.0, total)]
    ps = pauses(x)
    if len(ps) < n - 1:
        raise SpeechError("could not find the pauses between scenes")
    w = np.array([_weight(t) for t in texts], float)
    speech = total - sum(b - a for a, b in ps)
    target = np.cumsum(w)[:-1] / w.sum()                                  # share of SPOKEN time before each break
    pos, acc = [], 0.0
    for a, b in ps:
        pos.append((a - acc) / max(speech, 1e-6))
        acc += b - a
    score = lambda k, j: min(1.5, ps[j][1] - ps[j][0]) - 9.0 * abs(pos[j] - target[k])
    m = len(ps)
    best = np.full((n - 1, m), -1e18)
    back = np.zeros((n - 1, m), int)
    for j in range(m):
        best[0, j] = score(0, j)
    for k in range(1, n - 1):
        top, arg = -1e18, 0
        for j in range(1, m):
            if best[k - 1, j - 1] > top:
                top, arg = best[k - 1, j - 1], j - 1
            best[k, j] = top + score(k, j)
            back[k, j] = arg
    j = int(np.argmax(best[n - 2]))
    chosen = [j]
    for k in range(n - 2, 0, -1):
        j = int(back[k, j])
        chosen.append(j)
    chosen.reverse()
    segs, start = [], 0.0
    for j in chosen:
        a, b = ps[j]
        segs.append((start, a + min(0.12, (b - a) / 2)))
        start = b - min(0.08, (b - a) / 2)
    segs.append((start, total))
    spoken = []
    for a, b in segs:
        spoken.append(b - a - sum(max(0, min(b, q) - max(a, p)) for p, q in ps))
    rate = np.array(spoken) / w
    mid = np.median(rate)
    if mid <= 0 or (rate < 0.5 * mid).any() or (rate > 2.0 * mid).any():
        raise SpeechError("the pauses do not match the scenes")
    return segs


def words_from_pauses(x, text):
    """[(word, start, duration)] without a transcription service: words share the spoken time by length, pauses are skipped."""
    toks = text.split()
    if not toks:
        return []
    total = len(x) / SR
    ps = pauses(x, 0.12)
    hop = SR // 100
    env = np.abs(x[:len(x) // hop * hop]).reshape(-1, hop).max(axis=1)
    voiced = np.where(env > max(0.01, env.max() * 0.06))[0]
    a, b = (voiced[0] * 0.01, voiced[-1] * 0.01 + 0.01) if len(voiced) else (0.0, total)
    islands, cur = [], a
    for p, q in ps:
        if p > cur and q < b:
            islands.append((cur, p))
            cur = q
    islands.append((cur, b))
    spoken = sum(q - p for p, q in islands)

    def at(f):                                                            # fraction of spoken time -> clock time
        t = f * spoken
        for p, q in islands:
            if t <= q - p + 1e-9:
                return p + t
            t -= q - p
        return b
    w = np.array([len(t) + 1 for t in toks], float)
    e = np.concatenate([[0], np.cumsum(w)]) / w.sum()
    out = []
    for i, t in enumerate(toks):
        s = at(float(e[i]) + 1e-6)
        out.append((t, round(s, 3), round(max(0.05, at(float(e[i + 1])) - s), 3)))
    return out


def whisper_words(wav_path, lang, post=None):
    """Real word timings from Groq's free Whisper endpoint. None when no key or the call fails."""
    key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if not key:
        return None
    model = os.environ.get("GROQ_STT_MODEL") or "whisper-large-v3-turbo"
    b = uuid.uuid4().hex
    parts = []
    for k, v in (("model", model), ("response_format", "verbose_json"), ("timestamp_granularities[]", "word"), ("language", lang)):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
                 + Path(wav_path).read_bytes() + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    req = urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions", data=b"".join(parts), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "videobot/1.0"})
    try:
        with (post or urllib.request.urlopen)(req, timeout=90) as r:
            ws = json.loads(r.read().decode("utf-8")).get("words") or []
        return [(w["word"], float(w["start"]), float(w["end"])) for w in ws] or None
    except Exception:
        return None


def map_to_script(text, heard):
    """Put OUR words (correct spelling) on the clock of the transcribed words, matching by position in the text (works even when
    the transcription spells words differently)."""
    toks = text.split()
    if not toks or not heard:
        return None
    hl = np.array([len(w.strip()) + 1 for w, _, _ in heard], float)
    edges = np.concatenate([[0], np.cumsum(hl)]) / hl.sum()
    xs, ts = [], []
    for i, (_, s, e) in enumerate(heard):
        xs += [edges[i] + 1e-6, edges[i + 1]]
        ts += [s, e]
    ol = np.array([len(t) + 1 for t in toks], float)
    oe = np.concatenate([[0], np.cumsum(ol)]) / ol.sum()
    out = []
    for i, t in enumerate(toks):
        s = float(np.interp(oe[i] + 2e-6, xs, ts))
        e = float(np.interp(oe[i + 1], xs, ts))
        out.append((t, round(s, 3), round(max(0.05, e - s), 3)))
    return out


def write_wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


def synthesize(texts, lang, gender, depth, out_dir, post=None, stt=whisper_words, log=print):
    out_dir = Path(out_dir)
    voice = voice_name(gender, depth)
    clean = [re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", t)).strip() or "." for t in texts]
    # long scripts are spoken in chunks (same voice and direction) to stay inside the model's limit
    chunks, cur, size = [], [], 0
    for i, t in enumerate(clean):
        if cur and size + len(t) > 2200:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(t)
    chunks.append(cur)
    files = [None] * len(clean)
    for ch in chunks:
        ct = [clean[i] for i in ch]
        x = speak("\n\n".join(ct), lang, voice, depth, post=post, log=log)
        peak = float(np.abs(x).max()) or 1.0
        x = x * min(3.0, 0.89 / peak)
        for i, (a, b) in zip(ch, split_points(x, ct)):
            seg = np.array(x[int(a * SR):int(b * SR)], np.float32)
            fade = min(len(seg) // 2, int(0.012 * SR))
            if fade:
                seg[:fade] *= np.linspace(0, 1, fade)
                seg[-fade:] *= np.linspace(1, 0, fade)
            f = out_dir / f"scene_{i:02d}.natural.wav"
            write_wav(f, seg)
            heard = stt(f, lang) if stt else None
            words = map_to_script(texts[i], heard) or words_from_pauses(seg, texts[i])
            f.with_name(f.stem + ".words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
            files[i] = f
    return files
