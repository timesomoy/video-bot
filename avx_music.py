"""
avx_music.py - background music that cannot get a video muted or flagged.

WHY GENERATED MUSIC: Instagram/Facebook business accounts may not use the trending commercial songs (muting or strikes);
safe sources are Meta's Sound Collection, licensed royalty-free libraries, or ORIGINAL music. This module composes original
loops itself (no samples, nothing to license, safe on Instagram, TikTok and YouTube alike). They are deliberately simple,
low-key beds that sit under the voice.

STYLES        lofi (78 BPM chill) | upbeat (118 BPM bright) | tech (110 BPM pulsing synth) | ambient (70 BPM pads, no drums)
              | corporate (100 BPM light piano) | custom (your own licensed file: put it in the repo as music/custom.mp3)
CHOICES       none | auto | any style above.   auto = tech for screen demos, upbeat for animated explainers.
LEVEL         low (-26 dB under the voice, ducks while it speaks) | medium (-21 dB)

Tip for reach: audio is a discovery signal on Reels. If your account allows it, you can ALSO add a currently trending sound
inside Instagram at very low volume; keep this generated bed at "low" or choose "none" to leave the audio clean for that.
"""
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 24000
STYLES = ("lofi", "upbeat", "tech", "ambient", "corporate")
LEVELS_DB = {"low": -26.0, "medium": -21.0}
ROOT = Path(__file__).resolve().parent


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


def _adsr(n, a=0.01, d=0.1, s=0.6, r=0.2):
    t = np.arange(n) / SR
    env = np.ones(n)
    env = np.where(t < a, t / max(a, 1e-6), env)
    env = np.where((t >= a) & (t < a + d), 1 - (1 - s) * (t - a) / max(d, 1e-6), env)
    env = np.where(t >= a + d, s, env)
    tail = np.clip((n / SR - t) / max(r, 1e-6), 0, 1)
    return env * tail


def tone(freq, dur, kind="sine", gain=1.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    if kind == "pluck":
        y = sum(np.sin(2 * np.pi * freq * k * t) / k * np.exp(-t * (5 + 3 * k)) for k in range(1, 6))
        y = y * _adsr(n, 0.004, 0.05, 0.8, 0.05)
    elif kind == "rhodes":
        y = (np.sin(2 * np.pi * freq * t) + 0.38 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-3 * t) + 0.12 * np.sin(2 * np.pi * 5 * freq * t) * np.exp(-9 * t))
        y = y * (1 + 0.12 * np.sin(2 * np.pi * 4.6 * t)) * _adsr(n, 0.008, 0.5, 0.35, 0.35)
    elif kind == "piano":
        y = sum(np.sin(2 * np.pi * freq * k * t) / (k ** 1.3) * np.exp(-t * (2.5 + 1.8 * k)) for k in range(1, 7))
        y = y * _adsr(n, 0.003, 0.2, 0.3, 0.2)
    elif kind == "pad":
        y = np.zeros(n)
        for det in (-0.004, 0.0, 0.004):
            f = freq * (1 + det)
            y += sum(np.sin(2 * np.pi * f * k * t + k) / k for k in range(1, 6))
        y = y / 3 * (1 + 0.06 * np.sin(2 * np.pi * 0.25 * t)) * _adsr(n, min(0.9, dur * 0.4), 0.2, 0.8, min(1.0, dur * 0.4))
    elif kind == "arp":
        y = sum(np.sin(2 * np.pi * freq * k * t) / k for k in (1, 2, 3, 4, 5)) * np.exp(-t * 9) * _adsr(n, 0.003, 0.05, 0.7, 0.04)
    elif kind == "bass":
        y = np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(2 * np.pi * 2 * freq * t)
        y = y * _adsr(n, 0.01, 0.1, 0.7, 0.08)
    else:
        y = np.sin(2 * np.pi * freq * t) * _adsr(n, 0.01, 0.1, 0.7, 0.1)
    return (y * gain).astype(np.float32)


def kick():
    t = np.arange(int(0.26 * SR)) / SR
    ph = 2 * np.pi * np.cumsum(46 + 110 * np.exp(-t * 28)) / SR
    return (np.sin(ph) * np.exp(-t * 11)).astype(np.float32)


def snare(soft=1.0):
    rng = np.random.default_rng(5)
    t = np.arange(int(0.2 * SR)) / SR
    return ((rng.normal(0, 1, len(t)) * np.exp(-t * 20) * 0.5 + np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28) * 0.4) * soft).astype(np.float32)


def hat(open_=False):
    rng = np.random.default_rng(9)
    n = int((0.16 if open_ else 0.045) * SR)
    t = np.arange(n) / SR
    x = np.diff(rng.normal(0, 1, n + 1))
    return (x * np.exp(-t * (14 if open_ else 55)) * 0.35).astype(np.float32)


def _put(mix, s, at, gain=1.0):
    i = int(at * SR)
    if i >= len(mix) or i < 0:
        return
    j = min(len(mix), i + len(s))
    mix[i:j] += s[:j - i] * gain


def _lowpass(x, k):
    c = np.cumsum(np.insert(x, 0, 0.0))
    y = (c[k:] - c[:-k]) / k
    return np.concatenate([np.full(k - 1, y[0]), y]).astype(np.float32)


CH = {  # chord = MIDI notes
    "Fmaj7": [53, 57, 60, 64], "Em7": [52, 55, 59, 62], "Dm7": [50, 53, 57, 60], "Cmaj7": [48, 52, 55, 59],
    "C": [48, 52, 55], "G": [43, 47, 50], "Am": [45, 48, 52], "F": [41, 45, 48],
    "Cmaj9": [48, 55, 59, 64], "Am9": [45, 55, 59, 64], "Fmaj7b": [41, 52, 57, 60], "Gsus": [43, 50, 55, 62],
    "Bb": [46, 50, 53], "Dm": [50, 53, 57],
}


def compose(style, bars=16):
    bpm = {"lofi": 78, "upbeat": 118, "tech": 110, "ambient": 70, "corporate": 100}[style]
    beat = 60.0 / bpm
    bar = 4 * beat
    mix = np.zeros(int(bars * bar * SR) + SR, np.float32)
    rng = np.random.default_rng(11)
    prog = {"lofi": ["Fmaj7", "Em7", "Dm7", "Cmaj7"], "upbeat": ["C", "G", "Am", "F"], "tech": ["Am", "F", "C", "G"],
            "ambient": ["Cmaj9", "Am9", "Fmaj7b", "Gsus"], "corporate": ["C", "F", "G", "Am"]}[style]
    for b in range(bars):
        t0 = b * bar
        ch = CH[prog[b % 4]] if style != "tech" else CH[{"Am": "Am", "F": "F", "C": "C", "G": "G"}[prog[b % 4]]]
        if style == "lofi":
            for k, m in enumerate(ch):
                _put(mix, tone(mtof(m), bar * 0.98, "rhodes"), t0 + 0.012 * k, 0.16)
            _put(mix, tone(mtof(ch[0] - 12), beat * 1.8, "bass"), t0, 0.30)
            _put(mix, tone(mtof(ch[0] - 12), beat * 1.2, "bass"), t0 + 2.5 * beat, 0.26)
            _put(mix, kick(), t0, 0.55); _put(mix, kick(), t0 + 2.5 * beat + 0.02, 0.45)
            _put(mix, snare(0.6), t0 + beat, 0.4); _put(mix, snare(0.6), t0 + 3 * beat, 0.4)
            for h in range(8):
                _put(mix, hat(), t0 + h * beat / 2 + (0.035 if h % 2 else 0), 0.35 if h % 2 else 0.22)
        elif style == "upbeat":
            arp = [ch[0] + 12, ch[1] + 12, ch[2] + 12, ch[1] + 12] * 2
            for k, m in enumerate(arp):
                _put(mix, tone(mtof(m), beat * 0.5, "pluck"), t0 + k * beat / 2, 0.20)
            for k in range(8):
                _put(mix, tone(mtof(ch[0] - 12), beat * 0.45, "bass"), t0 + k * beat / 2, 0.24)
            for k in range(4):
                _put(mix, kick(), t0 + k * beat, 0.55)
                _put(mix, hat(), t0 + k * beat + beat / 2, 0.30)
            _put(mix, snare(0.8), t0 + beat, 0.45); _put(mix, snare(0.8), t0 + 3 * beat, 0.45)
        elif style == "tech":
            for k in range(16):
                m = ch[k % len(ch)] + (24 if (k // 4) % 2 else 12)
                pump = 1 - 0.55 * np.exp(-((k % 4) / 4.0) * 5)
                _put(mix, tone(mtof(m), beat / 4 * 0.9, "arp"), t0 + k * beat / 4, 0.15 * pump)
            for m in ch:
                _put(mix, tone(mtof(m), bar, "pad"), t0, 0.07)
            _put(mix, tone(mtof(ch[0] - 12), bar * 0.5, "bass"), t0, 0.26)
            _put(mix, tone(mtof(ch[0] - 12), bar * 0.5, "bass"), t0 + 2 * beat, 0.26)
            for k in range(4):
                _put(mix, kick(), t0 + k * beat, 0.50)
            for k in range(16):
                _put(mix, hat(open_=(k % 4 == 2)), t0 + k * beat / 4, 0.14 if k % 2 else 0.20)
        elif style == "ambient":
            for m in ch:
                _put(mix, tone(mtof(m), bar * 1.4, "pad"), t0, 0.12)
            pent = [60, 62, 64, 67, 69, 72]
            for k in range(2):
                _put(mix, tone(mtof(int(rng.choice(pent)) + 12), beat * 3, "rhodes"), t0 + (0.6 + 1.9 * k) * beat + float(rng.random()) * 0.3, 0.06)
        else:                                                                            # corporate: light piano + shaker
            arp = [ch[0] + 12, ch[2] + 12, ch[1] + 12, ch[2] + 12, ch[0] + 24, ch[2] + 12, ch[1] + 12, ch[2] + 12]
            for k, m in enumerate(arp):
                _put(mix, tone(mtof(m), beat * 0.9, "piano"), t0 + k * beat / 2, 0.20)
            _put(mix, tone(mtof(ch[0] - 12), beat * 3.5, "bass"), t0, 0.22)
            _put(mix, kick(), t0, 0.40); _put(mix, kick(), t0 + 2 * beat, 0.40)
            for k in range(8):
                _put(mix, hat(), t0 + k * beat / 2, 0.12)
    mix = mix[:int(bars * bar * SR)]
    if style in ("lofi",):
        mix = _lowpass(mix, 5)
        crackle = (rng.random(len(mix)) > 0.9994).astype(np.float32) * rng.normal(0, 0.05, len(mix)).astype(np.float32)
        mix = mix + crackle
    peak = float(np.abs(mix).max()) or 1.0
    return (mix / peak * 0.5).astype(np.float32), bar * bars


def make_track(style, seconds, out_wav):
    """A loop of `style` tiled (cross-faded) to at least `seconds`, written as 24 kHz mono wav."""
    import wave
    loop, dur = compose(style)
    xf = int(0.8 * SR)
    need = int((seconds + 2) * SR)
    out = loop.copy()
    while len(out) < need:
        nxt = loop.copy()
        w = np.linspace(0, 1, xf).astype(np.float32)
        out[-xf:] = out[-xf:] * (1 - w) + nxt[:xf] * w
        out = np.concatenate([out, nxt[xf:]])
    pcm = (out[:need] * 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    return Path(out_wav)


def resolve(choice, kind, work, seconds, level="low"):
    """-> (music file or None, volume factor 0..1). choice: none|auto|<style>|custom."""
    c = (choice or "auto").lower()
    if c == "none":
        return None, 0.0
    if c == "auto":
        c = "upbeat" if kind == "animation" else "tech"
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    vol = 10 ** (LEVELS_DB.get(level, LEVELS_DB["low"]) / 20.0) * 3.2          # relative to the loudness-normalised voice (music is peak 0.5)
    if c == "custom":
        for ext in ("mp3", "wav", "m4a", "ogg"):
            p = ROOT / "music" / f"custom.{ext}"
            if p.exists():
                return p, vol
        c = "tech"                                                                # no custom file: fall back to a generated style
    if c not in STYLES:
        c = "tech"
    return make_track(c, seconds, work / f"bed_{c}.wav"), vol


def add_bed(voice_wav, music_path, volume, total, out_wav):
    """Voice + music that ducks while the voice speaks; faded in/out. ffmpeg only."""
    fi, fo = 0.8, 1.6
    fc = (f"[0:a]apad=whole_dur={total:.3f},asplit[v1][v2];[1:a]volume={volume:.4f},afade=t=in:st=0:d={fi},afade=t=out:st={max(0, total - fo):.2f}:d={fo}[m];"
          f"[m][v1]sidechaincompress=threshold=0.015:ratio=12:attack=25:release=450[md];"
          f"[md][v2]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95[a]")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(voice_wav), "-stream_loop", "-1", "-i", str(music_path), "-filter_complex", fc,
                        "-map", "[a]", "-t", f"{total:.3f}", str(out_wav)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("music mixing failed: " + r.stderr[-300:])
    return Path(out_wav)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "demo":                  # python avx_music.py demo outfolder   -> 20 s of every style
        out = Path(sys.argv[2])
        out.mkdir(parents=True, exist_ok=True)
        for st in STYLES:
            print(make_track(st, 20, out / f"{st}.wav"))
    else:
        print(__doc__)
