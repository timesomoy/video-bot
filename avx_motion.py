"""
avx_motion.py - the second kind of video: an ANIMATED EXPLAINER (motion graphics), like your reference clip.

Pipeline (all free, all in the same sandbox job):
  1. Gemini writes a STORYBOARD (JSON): scenes made from a fixed library of components (hook, step, stat, compare, recap;
     window rows: input, status, code, tree, list, banner, cards, icons, text). Fixed components = consistent, good-looking
     results; the AI only fills in the words and the content.  (No image/video AI is needed for this style.)
  2. The voice is generated FIRST (edge-tts; English, Bangla, Hindi) so every animation is timed to the narration.
  3. avx_motion_html builds one HTML page whose animation is a pure function of time; Chrome renders it frame by frame.
  4. Voice + small synthesized sound effects are mixed and everything is encoded to MP4.

Languages: english | bangla | hindi. For "hinglish" captions the AI writes `say` in Devanagari (the voice reads it correctly)
and `show` in Latin letters (what is displayed); word counts are kept equal so the highlighted word follows the voice.
"""
import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

import avx_gemini

ROOT = Path(__file__).resolve().parent
FPS = 30
SCENE_TYPES = ("hook", "step", "stat", "compare", "recap")
ROW_KINDS = ("input", "status", "code", "tree", "list", "banner", "cards", "icons", "text")
THEME_NAMES = ("paper", "dark", "mint", "sunset")

STORYBOARD_RULES = """You design short vertical animated explainer videos (like a clean motion-graphics reel). You output ONLY one JSON object, no markdown, no commentary.

SCHEMA
{
 "title": "short headline",
 "language": "english" | "bangla" | "hindi",
 "theme": "paper" | "dark" | "mint" | "sunset",
 "scenes": [ SCENE, ... ]
}
Every SCENE has: "type", "say" (the narration the voice reads, 1-2 short sentences, 8-18 words), optional "show" (see LANGUAGE), "label" (tiny mono tag like "no. 2 · sitemap", max 40 chars).
SCENE TYPES
 hook    : "title": ["WEBSITE", "*BANA* LI?"] (1-3 lines; wrap ONE word in *stars* for the serif-italic accent), optional "sticker": "BADHAI HOI! 🎉", optional "window".
 step    : "num": 1..N (steps in order), "title": ["GOOGLE *Search Console*"], "sub": "tiny caps subtitle", "window": {...}, optional "sticker".
 stat    : "number": "90%", "caption": "LOG YE 5 KAAM BHOOL JATE HAIN", optional "window".
 compare : "title": ["BORING vs *PRO*"], "left": {"title": "BINA", "items": ["...","..."]}, "right": {"title": "ISKE SAATH", "items": ["...","..."]}.
 recap   : "title": ["POORI *CHECKLIST*"], "items": ["step 1 name","step 2 name",...], "cta": "LINK BIO ME HAI", optional "link": "short-link.com/x".
WINDOW = {"url": "tumhari-website.com", "tag": "FREE TOOL" (optional), "rows": [ROW, ...]}  max 4 rows, each ROW has "kind" and optional "cue": a word from the narration that shows when the row should appear:
 input  : {"kind":"input","label":"URL PREFIX ADD KARO","text":"https://tumhari-website.com","button":"+ ADD"}
 status : {"kind":"status","text":"ADDED ✓","ok":true,"bar":80}      (bar = progress 0-100, optional)
 code   : {"kind":"code","lines":["# My Website","## Pages","- /guides","- /about"]}  (max 7 short lines)
 tree   : {"kind":"tree","root":"HOME","children":["BLOG","ABOUT","COURSE","CONTACT"]}
 list   : {"kind":"list","items":["Google Search Console","Sitemap"],"mode":"check"|"cross"}
 banner : {"kind":"banner","text":"90% LOG YE 5 KAAM BHOOL JATE HAIN","warn":false}
 cards  : {"kind":"cards","cards":[{"emoji":"💬","text":"WhatsApp"},{"emoji":"💼","text":"LinkedIn"}]}
 icons  : {"kind":"icons","icons":[{"emoji":"✦"},{"emoji":"✺"},{"emoji":"✷"}]}
 text   : {"kind":"text","text":"one short sentence"}
STRUCTURE: scene 1 = hook (a question or bold promise), then the steps/stats/compare scenes that teach the topic in order, the LAST scene = recap with a call to action.
Use real, correct, useful content (real tool names, real settings). Keep every text short: titles max 3 lines of max 14 characters; row texts max 40 characters. Do not invent statistics you are not sure about (use a stat scene only for a safe, well-known figure or a clearly rhetorical number).
Total about <<SECONDS>> seconds = <<SCENES>> scenes (about 5 seconds each).
LANGUAGE: <<LANGUAGE_RULE>>"""


def language_rule(language):
    lang = (language or "english").lower()
    if lang in ("hindi", "hinglish"):
        return ('"language":"hindi". Write "say" in DEVANAGARI Hindi (natural spoken Hindi, simple words, English tech words may stay in Latin letters). '
                'ALSO write "show": the SAME sentence in Latin letters (Hinglish) with EXACTLY the same number of words in the same order. All on-screen texts (titles, rows, labels) are in Hinglish (Latin letters).')
    if lang in ("bangla", "bengali", "bn"):
        return '"language":"bangla". Write "say" in Bengali script (natural spoken Bangla); do not write "show" (the same text is displayed). On-screen titles/rows may use Bengali or short English tech words.'
    return '"language":"english". Write "say" in clear conversational English; do not write "show".'


def build_system(language="english", seconds=60, style=""):
    scenes = "7 to 9" if seconds <= 45 else ("9 to 13" if seconds <= 75 else "12 to 16")
    s = (STORYBOARD_RULES.replace("<<SECONDS>>", str(seconds)).replace("<<SCENES>>", scenes).replace("<<LANGUAGE_RULE>>", language_rule(language)))
    if (style or "").strip():
        s += "\nVIDEO TYPE chosen by the user (obey tone, audience and pace): " + style.strip()[:500]
    return s


def _clip(s, n):
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def validate_storyboard(sb, language="english"):
    """Normalise whatever the AI returned into a safe storyboard; raise ValueError if unusable."""
    if not isinstance(sb, dict) or not isinstance(sb.get("scenes"), list):
        raise ValueError("storyboard has no scenes")
    out = {"title": _clip(sb.get("title"), 60) or "Explainer", "language": (sb.get("language") or language or "english").lower(),
           "theme": sb.get("theme") if sb.get("theme") in THEME_NAMES else "paper", "scenes": []}
    step_no = 0
    for sc in sb["scenes"][:18]:
        if not isinstance(sc, dict) or not _clip(sc.get("say"), 400):
            continue
        t = sc.get("type") if sc.get("type") in SCENE_TYPES else "step"
        n = {"type": t, "say": _clip(sc["say"], 260), "label": _clip(sc.get("label"), 42)}
        if _clip(sc.get("show"), 300):
            n["show"] = _clip(sc["show"], 300)
        title = sc.get("title", [])
        title = [title] if isinstance(title, str) else (title if isinstance(title, list) else [])
        n["title"] = [_clip(x, 32) for x in title[:3] if _clip(x, 32)] or [n["label"].upper() or "..."]
        if t == "step":
            step_no += 1
            n["num"] = step_no
            n["sub"] = _clip(sc.get("sub"), 50)
        for k in ("sticker", "caption", "cta", "link", "number", "prefix", "suffix"):
            if sc.get(k) not in (None, ""):
                n[k] = _clip(sc[k], 40)
        if sc.get("sticker_red"):
            n["sticker_red"] = True
        if t == "compare":
            for side in ("left", "right"):
                d = sc.get(side) or {}
                n[side] = {"title": _clip(d.get("title"), 16), "items": [_clip(x, 34) for x in (d.get("items") or [])[:4]]}
        if t == "recap":
            n["items"] = [_clip(x, 32) for x in (sc.get("items") or [])[:6]]
        win = sc.get("window")
        if isinstance(win, dict):
            rows = []
            for r in (win.get("rows") or [])[:4]:
                if not isinstance(r, dict) or r.get("kind") not in ROW_KINDS:
                    continue
                k = r["kind"]
                row = {"kind": k, "cue": _clip(r.get("cue"), 20)}
                if k == "input":
                    row.update(label=_clip(r.get("label"), 34), text=_clip(r.get("text"), 36), button=_clip(r.get("button"), 10))
                elif k == "status":
                    row.update(text=_clip(r.get("text"), 22), ok=bool(r.get("ok", True)), bar=max(0, min(100, int(r.get("bar") or 0))) if str(r.get("bar") or "0").lstrip("-").isdigit() else 0)
                elif k == "code":
                    row["lines"] = [_clip(x, 32) for x in (r.get("lines") or [])[:7]]
                elif k == "banner":
                    row.update(text=_clip(r.get("text"), 48), warn=bool(r.get("warn")))
                elif k == "list":
                    row.update(items=[_clip(x, 34) for x in (r.get("items") or [])[:5]], mode="cross" if r.get("mode") == "cross" else "check")
                elif k == "cards":
                    row["cards"] = [{"emoji": _clip(c.get("emoji"), 4) or "⭐", "text": _clip(c.get("text"), 12)} for c in (r.get("cards") or [])[:4] if isinstance(c, dict)]
                elif k == "icons":
                    row["icons"] = [{"emoji": _clip(c.get("emoji"), 4) or "✦"} for c in (r.get("icons") or [])[:4] if isinstance(c, dict)]
                elif k == "tree":
                    row.update(root=_clip(r.get("root"), 14) or "HOME", children=[_clip(x, 10) for x in (r.get("children") or [])[:4]])
                else:
                    row["text"] = _clip(r.get("text"), 70)
                rows.append(row)
            n["window"] = {"url": _clip(win.get("url"), 40), "tag": _clip(win.get("tag"), 12), "rows": rows}
        out["scenes"].append(n)
    if len(out["scenes"]) < 3:
        raise ValueError("storyboard has fewer than 3 usable scenes")
    if out["scenes"][-1]["type"] != "recap":                         # always finish with a call to action
        out["scenes"][-1]["type"] = out["scenes"][-1]["type"]
    return out


def parse_json_loose(text):
    t = (text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)
        if not m:
            raise ValueError("no JSON in the answer")
        return json.loads(m.group(0))


def generate_storyboard(idea, style="", language="english", seconds=60, complete_fn=None):
    complete_fn = complete_fn or avx_gemini.complete
    system = build_system(language, seconds, style)
    user = f"Make the storyboard for this video idea:\n{idea.strip()[:1200]}"
    last_err = None
    for attempt in range(2):
        raw = complete_fn(system, user if attempt == 0 else user + f"\n\nYour last answer was invalid ({last_err}). Output ONLY the JSON object.", max_tokens=6000)
        try:
            return validate_storyboard(parse_json_loose(raw), language)
        except Exception as e:
            last_err = str(e)[:120]
    raise avx_gemini.GeminiError("the storyboard was not valid: " + str(last_err))


# ------------------------------------------------------------------------------------------------------------------
# timing, sound, render
# ------------------------------------------------------------------------------------------------------------------
PRE, TAIL = 0.55, 0.5


def map_show_words(say_words, show_text):
    """say_words: [(w, abs_start, abs_end)]; show_text: displayed text. -> [(display_word, s, e)] (same timing, 1:1 if counts match)."""
    show = show_text.split() if show_text else [w[0] for w in say_words]
    if not say_words:
        return []
    if len(show) == len(say_words):
        return [(show[i], say_words[i][1], say_words[i][2]) for i in range(len(show))]
    t0, t1 = say_words[0][1], say_words[-1][2]                      # counts differ: spread by character weight
    tot = sum(len(w) + 1 for w in show)
    out, acc = [], 0
    for w in show:
        s = t0 + (t1 - t0) * acc / tot
        acc += len(w) + 1
        out.append((w, s, t0 + (t1 - t0) * acc / tot))
    return out


def build_timing(av, sb, voice_files, durs):
    timing, cur = [], 0.0
    for sc, f, D in zip(sb["scenes"], voice_files, durs):
        t0 = cur
        v0 = t0 + PRE
        t1 = v0 + D + TAIL
        raw = av.load_words(f, sc["say"], D)                         # [(word, start, dur)] in voice time
        words = [(w, v0 + s, v0 + s + d) for w, s, d in raw]
        timing.append({"t0": t0, "t1": t1, "v0": v0, "D": D, "words": words, "show": map_show_words(words, sc.get("show", ""))})
        cur = t1
    return timing, cur


def synth_sfx(events, total, sr=24000):
    """Tiny soft sound effects (pop / whoosh / tick), generated here: nothing to license. events = [(time, kind)]"""
    out = np.zeros(int(total * sr) + sr, np.float32)
    rng = np.random.default_rng(3)
    for t, kind in events:
        i = int(t * sr)
        if kind == "whoosh":
            n = int(0.28 * sr)
            x = rng.normal(0, 1, n)
            k = np.convolve(x, np.ones(40) / 40, mode="same")
            env = np.sin(np.linspace(0, np.pi, n)) ** 2
            s = k * env * 0.16
        else:
            n = int(0.09 * sr)
            tt = np.arange(n) / sr
            f = 540 if kind == "pop" else 880
            s = np.sin(2 * np.pi * f * tt * (1 + 0.5 * np.exp(-tt * 40))) * np.exp(-tt * 38) * 0.20
        j = min(len(out), i + len(s))
        if i >= 0 and j > i:
            out[i:j] += s[:j - i].astype(np.float32)
    return out


def decode_mono(path, sr=24000):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def mix_audio(voice_files, timing, sfx_events, total, out_wav, sr=24000):
    import wave
    mix = synth_sfx(sfx_events, total, sr)
    for f, tm in zip(voice_files, timing):
        v = decode_mono(f, sr)
        i = int(tm["v0"] * sr)
        j = min(len(mix), i + len(v))
        mix[i:j] += v[:j - i]
    peak = float(np.abs(mix).max()) or 1.0
    if peak > 0.97:
        mix *= 0.97 / peak
    pcm = (mix[:int(total * sr)] * 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return out_wav


def sfx_from_html(scene_html, t0):
    ev = [(t0 + 0.04, "whoosh")]
    for kind, at in re.findall(r'data-anim="(pop|win|check)" data-at="([\d.]+)"', scene_html):
        ev.append((float(at) + 0.02, "pop" if kind == "win" else "tick" if kind == "check" else "pop"))
    return ev[:40]


def render_frames(av, html_path, total, out_mp4, audio_wav, scale=2, size=(1080, 1920), log=print, stills=None):
    """Chrome renders seek(t) for every frame; ffmpeg encodes. `stills` = {time: path} saves PNG previews instead (testing)."""
    from playwright.sync_api import sync_playwright
    n = int(math.ceil(total * FPS))
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=av.find_browser(), headless=True, args=["--no-sandbox", "--disable-gpu", "--font-render-hinting=none"])
        page = browser.new_page(viewport={"width": 360, "height": 640}, device_scale_factor=scale)
        page.goto(Path(html_path).resolve().as_uri())
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(400)
        if stills:
            for t, path in stills.items():
                page.evaluate("t => seek(t)", t)
                page.screenshot(path=str(path), type="png")
            browser.close()
            return None
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-", "-i", str(audio_wav),
               "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
               "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(out_mp4)]
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        t_start = time.time()
        try:
            for k in range(n):
                page.evaluate("t => seek(t)", k / FPS)
                ff.stdin.write(page.screenshot(type="jpeg", quality=92))
                if k and k % max(1, n // 8) == 0:
                    log(f"    rendered {k}/{n} frames ({time.time() - t_start:.0f}s)")
        finally:
            ff.stdin.close()
            ff.wait()
            browser.close()
    return out_mp4


def run_animation(job, av, idea, opts, notify=print):
    """Whole animated video, voice first. `job` is an autovideo.Job (paths); returns the output path."""
    language = (opts.get("language") or "english").lower()
    seconds = int(opts.get("seconds") or 60)
    if isinstance(idea, dict):
        sb = validate_storyboard(idea, language)
    elif avx_gemini.configured():
        notify("🧠 Designing the storyboard with Gemini ...")
        sb = generate_storyboard(idea, opts.get("video_type", ""), language, seconds)
    else:
        raise RuntimeError("Animated videos need the Gemini key in the back end (it writes the storyboard).")
    if opts.get("theme") in THEME_NAMES:
        sb["theme"] = opts["theme"]
    job.work.mkdir(parents=True, exist_ok=True)
    (job.work / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=1), encoding="utf-8")
    notify(f"🎞 Storyboard ready: {len(sb['scenes'])} scenes. Recording the voice first ...")
    # voice first: the scene texts in `say` (Devanagari/Bengali/English); depth only for English-like voices
    plan_like = {"scenes": [{"say": s["say"]} for s in sb["scenes"]], "gender": opts.get("gender"), "meta": {}}
    vcfg = av.resolve_voice(plan_like, (opts.get("gender") or "") or None, opts.get("depth"))
    files = av.make_voice(job.work, plan_like["scenes"], vcfg)
    durs = [av.media_duration(f) for f in files]
    timing, total = build_timing(av, sb, files, durs)
    import avx_motion_html as mh
    html_doc, scene_docs = mh.build_html(sb, timing, sb["theme"])
    hdir = job.work / "motion"
    hdir.mkdir(exist_ok=True)
    (hdir / "fonts").mkdir(exist_ok=True)
    for f in ("Inter-ExtraBold.otf", "Poppins-Bold.ttf", "Lora-Variable.ttf"):
        shutil.copy(ROOT / "fonts" / f, hdir / "fonts" / f)
    (hdir / "index.html").write_text(html_doc, encoding="utf-8")
    sfx = []
    for i, tm in enumerate(timing):
        sfx += sfx_from_html(scene_docs[i], tm["t0"])
    audio = mix_audio(files, timing, sfx, total, job.work / "motion_audio.wav")
    import avx_music
    bed, bed_vol = avx_music.resolve(opts.get("music"), "animation", job.work / "music", total, opts.get("music_level") or "low")
    if bed:
        audio = avx_music.add_bed(audio, bed, bed_vol, total, job.work / "motion_audio_music.wav")
        print(f"  music: {Path(bed).stem.replace('bed_', '')} ({opts.get('music_level') or 'low'})")
    notify(f"🎬 Rendering {total:.0f} s of animation (about {max(2, int(total * 3.5 / 60))}-{max(4, int(total * 7 / 60))} minutes) ...")
    out = next(iter(job.outs.values()))
    out.parent.mkdir(parents=True, exist_ok=True)
    render_frames(av, hdir / "index.html", total, out, audio, scale=int(opts.get("scale") or 2), log=lambda m: print(m))
    # transcript (same format as the screen videos)
    lines = [sb["title"], ""]
    for sc, tm in zip(sb["scenes"], timing):
        m, s = divmod(int(tm["v0"]), 60)
        lines.append(f"[{m:02d}:{s:02d}] {sc.get('show') or sc['say']}")
    job.transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
