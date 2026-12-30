"""
avx_voice.py - make the narrator sound deeper.

Why the old voice was not deep: `voice-lab` picked the voice whose pitch was CLOSEST to the reference video's speaker
(median ~176 Hz, a fairly high voice), which selected en-US-GuyNeural with +9 Hz (~180 Hz). A deep narrator sits around
100-125 Hz. This module does two things:

  1. picks a naturally deep base voice and lowers its pitch a little in the TTS request, and
  2. post-processes each scene with ffmpeg: a small pitch/formant drop (asetrate + atempo, so duration is unchanged and the
     subtitle timings stay exact), chest-warmth EQ, de-harshing and gentle compression.

Depth levels:  0 natural | 1 warm | 2 deep (default) | 3 very deep
Measure the result on any file:   python avx_voice.py measure voice.mp3
"""
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_DEPTH = 1
# More natural pick first (multilingual neural voices), classic ones as fallbacks if a voice is not available
DEEP_VOICES = ["en-US-AndrewMultilingualNeural", "en-US-AndrewNeural", "en-US-ChristopherNeural", "en-US-EricNeural"]      # (Brian is monotone: measured pitch range 22 Hz vs Andrew 44 Hz)
FEMALE_VOICES = ["en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural", "en-US-AvaNeural", "en-US-JennyNeural"]
# level: (tts pitch Hz offset, formant-preserving pitch ratio, low boost dB @110Hz, body dB @230Hz, presence dB @3.4kHz, treble dB)
# v6.1: NO compressor and no resampling-based pitch shift any more. Measured on real voice samples: the old chain squeezed the pitch range
# (p25-p75 from about 40 Hz to about 20 Hz) and made the sound boomy; that is what "robotic" was.
LEVELS = {
    0: (0, 1.00, 0.0, 0.0, 0.0, 0.0),
    1: (0, 1.00, 1.5, 0.5, -0.8, 0.0),
    2: (-4, 0.965, 2.0, 1.0, -1.0, -1.0),
    3: (-8, 0.93, 3.0, 1.5, -1.5, -2.0),
}
LEVEL_NAMES = {0: "natural", 1: "warm", 2: "deep", 3: "very deep"}

EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")
BASE_RATES = [0, 2, -1, 3, 0, -2, 1, 2]                          # a little pacing variety from scene to scene (percent)


def prepare_tts_text(text, lang="en"):
    """What the voice actually reads: no emoji/markup/URLs, spoken forms for symbols and short numbers, sentence-final punctuation
    (the engine only pauses and falls in pitch where there is punctuation)."""
    t = str(text or "")
    t = re.sub(r"https?://\S+|www\.\S+", "", t)
    t = EMOJI.sub("", t)
    t = re.sub(r"[*_`#~^|\[\]{}<>]", " ", t)
    t = t.replace("\u2014", ", ").replace("\u2013", ", ").replace(" - ", ", ").replace("...", "\u2026")
    if lang == "en":
        t = t.replace("&", " and ").replace("e.g.", "for example").replace("i.e.", "that is").replace(" vs ", " versus ").replace(" vs. ", " versus ")
        t = re.sub(r"(\d+(?:\.\d+)?)\s?%", r"\1 percent", t)
        t = re.sub(r"(\d+(?:\.\d+)?)\s?[kK]\b", r"\1 thousand", t)
        t = re.sub(r"(\d+(?:\.\d+)?)\s?[mM]\b", r"\1 million", t)
    t = re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\s+", " ", t))
    t = re.sub(r"([,;:])\s*(?:[,;:]\s*)+", r"\1 ", t).strip(" ,")
    if t and t[-1] not in ".!?\u2026\u0964":
        t += "\u0964" if lang in ("bn", "hi") else "."
    return t


def scene_rate(base, i):
    """'+2%' + a small per-scene offset -> '+4%' (kept within +-8%)."""
    try:
        b = int(str(base).replace("%", "").replace("+", ""))
    except ValueError:
        b = 0
    r = max(-8, min(8, b + BASE_RATES[i % len(BASE_RATES)]))
    return f"{r:+d}%"


def clamp_depth(v):
    try:
        return max(0, min(3, int(v)))
    except (TypeError, ValueError):
        return DEFAULT_DEPTH


def tts_pitch(level):
    """edge-tts pitch string for this depth level, e.g. '-12Hz'."""
    return f"{LEVELS[clamp_depth(level)][0]:+d}Hz"


def _has_rubberband():
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        return " rubberband " in out
    except Exception:
        return False


def filter_chain(level, sr=24000, rubberband=None):
    _, ratio, low, body, pres, treb = LEVELS[clamp_depth(level)]
    rb = _has_rubberband() if rubberband is None else rubberband
    parts = ["highpass=f=60"]
    if ratio != 1.0:
        if rb:                                                  # formant-preserving: the voice stays a person, just lower
            parts.append(f"rubberband=pitch={ratio}:formant=preserved:pitchq=quality")
        else:                                                   # fallback (changes formants a little): much milder than before
            parts += [f"asetrate={int(sr * (1 + (ratio - 1) * 0.6))}", f"aresample={sr}", f"atempo={1 / (1 + (ratio - 1) * 0.6):.5f}"]
    if low:
        parts.append(f"equalizer=f=110:t=q:w=1.0:g={low}")
    if body:
        parts.append(f"equalizer=f=230:t=q:w=1.2:g={body}")
    if pres:
        parts.append(f"equalizer=f=3400:t=q:w=1.4:g={pres}")
    if treb:
        parts.append(f"treble=g={treb}:f=7000")
    parts.append("alimiter=limit=0.95")
    return ",".join(parts)


def deepen(src, dst, level=DEFAULT_DEPTH, sr=24000):
    """src (mp3/wav) -> dst (wav, mono). Same duration as src (within a few ms). Level 0 only converts."""
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ac", "1", "-ar", str(sr), "-af", filter_chain(level, sr), str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("voice processing failed: " + r.stderr[-400:])
    return Path(dst)


def f0_yin(path, sr=16000, fmin=60.0, fmax=330.0, thresh=0.12):
    """Median fundamental frequency (Hz) with a YIN-style estimator (cumulative-mean-normalised difference function).
    Much less prone to octave errors than plain autocorrelation. Returns (median, p25, p75, voiced_frames)."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32).astype(np.float64)
    if len(x) < sr:
        return 0.0, 0.0, 0.0, 0
    x = x / (np.percentile(np.abs(x), 99.5) + 1e-9)
    n, hop = int(0.045 * sr), int(0.010 * sr)
    tmin, tmax = int(sr / fmax), int(sr / fmin)
    out = []
    for i in range(0, len(x) - n - tmax, hop):
        fr = x[i:i + n + tmax]
        if np.sqrt(np.mean(fr[:n] ** 2)) < 0.06:
            continue
        d = np.empty(tmax + 1)
        d[0] = 0
        a = fr[:n]
        for t in range(1, tmax + 1):
            diff = a - fr[t:t + n]
            d[t] = np.dot(diff, diff)
        cm = np.cumsum(d[1:]) / np.arange(1, tmax + 1)
        dn = np.ones(tmax + 1)
        dn[1:] = d[1:] / (cm + 1e-12)
        t = tmin
        while t < tmax and dn[t] > thresh:
            t += 1
        if t >= tmax:
            continue
        while t + 1 < tmax and dn[t + 1] < dn[t]:
            t += 1
        if 0 < t < tmax:
            y0, y1, y2 = dn[t - 1], dn[t], dn[t + 1]
            den = (y0 - 2 * y1 + y2)
            t = t + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0)
        out.append(sr / t)
    if not out:
        return 0.0, 0.0, 0.0, 0
    o = np.array(out)
    return float(np.median(o)), float(np.percentile(o, 25)), float(np.percentile(o, 75)), len(o)


def spectral_stats(path, sr=16000):
    """(low_share, centroid_hz): share of energy below 250 Hz, and the spectral centroid of the speech."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, np.float32)
    n = 2048
    keep = [x[i:i + n] for i in range(0, len(x) - n, n // 2) if float(np.sqrt(np.mean(x[i:i + n] ** 2))) > 0.02 * (np.abs(x).max() + 1e-9) * 3]
    if not keep:
        return 0.0, 0.0
    P = np.mean([np.abs(np.fft.rfft(k * np.hanning(n))) ** 2 for k in keep], axis=0)
    f = np.fft.rfftfreq(n, 1 / sr)
    return float(P[(f >= 60) & (f < 250)].sum() / P[(f >= 60) & (f < 5000)].sum()), float((f[(f >= 60) & (f < 5000)] * P[(f >= 60) & (f < 5000)]).sum() / P[(f >= 60) & (f < 5000)].sum())


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "measure":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import autovideo as av
        m, p25, p75, nv = f0_yin(sys.argv[2])
        lo, c = spectral_stats(sys.argv[2])
        print(f"median pitch {m:.1f} Hz (p25 {p25:.0f} / p75 {p75:.0f}, {nv} voiced frames) | low-band (60-250 Hz) share {lo * 100:.1f}% | spectral centroid {c:.0f} Hz")
    else:
        print(__doc__)
