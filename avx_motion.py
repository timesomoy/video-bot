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
ROW_KINDS = ("input", "status", "code", "tree", "list", "banner", "cards", "icons", "text", "shot", "chat", "flow", "chart", "terminal")
THEME_NAMES = ("paper", "dark", "mint", "sunset")

STORYBOARD_RULES = """You design short vertical animated explainer videos (like a clean motion-graphics reel). You output ONLY one JSON object, no markdown, no commentary.

SCHEMA
{
 "title": "short headline",
 "language": "english" | "bangla" | "hindi",
 "theme": "paper" | "dark" | "mint" | "sunset",
 "scenes": [ SCENE, ... ]
}
Every SCENE has: "type", "say" (the narration the voice reads: TWO short sentences, 14-24 words, written the way a person TALKS: contractions, a question to the viewer now and then, commas where a speaker breathes, numbers said naturally), optional "show" (see LANGUAGE), "label" (tiny mono tag like "no. 2 · sitemap", max 40 chars).
EVERY SCENE MUST BE RICH (the screen must never look empty): a window with 3 or 4 rows of DIFFERENT kinds, plus "chips" (2-4 short tags, e.g. ["Rust","MCP","CLI"]) and/or "facts" (2-3 cards: {"big":"6.8k","small":"GitHub stars"}), and a "sticker" in at least every second scene. Use the exact names, numbers and facts from the SOURCE NOTES when they are given; never invent numbers.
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
 shot   : {"kind":"shot","url":"https://real-site.com/page"}   a REAL screenshot of that page, slowly scrolled. ONLY URLs that appear in the SOURCE NOTES / idea, or the well-known home page of the tool being discussed. Use it in 2 or 3 scenes.
 chat   : {"kind":"chat","messages":[{"from":"you","text":"Make me a logo"},{"from":"ai","text":"Here are 3 ideas"}]}   (2-4 short bubbles)
 flow   : {"kind":"flow","steps":["Photo","AI model","3D effect"]}      (how something works, 3-4 short nodes)
 chart  : {"kind":"chart","unit":"MB","bars":[{"label":"Blender","value":900},{"label":"Forma","value":1.2}]}   (ONLY real numbers from the notes)
 terminal: {"kind":"terminal","command":"pnpm add img-auto-parallax","output":["added 1 package"]}
Optional on any scene: "chips": ["tag","tag"], "facts": [{"big":"6.8k","small":"stars"}], "callout": "short pointer text".
STRUCTURE: scene 1 = hook (a question or bold promise), then the steps/stats/compare scenes that teach the topic in order, the LAST scene = recap with a call to action.
Use real, correct, useful content (real tool names, real settings). Keep every text short: titles max 3 lines of max 14 characters; row texts max 40 characters. Do not invent statistics you are not sure about (use a stat scene only for a safe, well-known figure or a clearly rhetorical number).
TEACH, do not just announce: what problem it solves, how it works (flow), how to start (terminal / input / chat), a concrete example, one honest limit, who it is for. Never give two neighbouring scenes the same row kinds.
A "stat" scene needs a real, meaningful number (stars, size, price) written exactly, such as "2.8K" or "1.2 MB"; never use a stat scene for numbers like 1.
Total about <<SECONDS>> seconds = <<SCENES>> scenes (about 5-6 seconds each).
LANGUAGE: <<LANGUAGE_RULE>>"""


def language_rule(language):
    lang = (language or "english").lower()
    if lang in ("hindi", "hinglish"):
        return ('"language":"hindi". Write "say" in DEVANAGARI Hindi (natural spoken Hindi, simple words, English tech words may stay in Latin letters). '
                'ALSO write "show": the SAME sentence in Latin letters (Hinglish) with EXACTLY the same number of words in the same order. All on-screen texts (titles, rows, labels) are in Hinglish (Latin letters).')
    if lang in ("bangla", "bengali", "bn"):
        return ('"language":"bangla". EVERYTHING the viewer hears or reads is in BENGALI SCRIPT: "say", titles, subtitles, labels, rows, chips, facts, stickers, items, cta. '
                'NEVER write Bangla in Latin letters ("Banglish" like "kore kore thake" is FORBIDDEN: the Bengali voice cannot read it and it looks cheap). '
                'Write English/tech words the way they are SPOKEN in Bengali script (ওয়েবসাইট, গুগল, গিটহাব, এআই, ফ্রি). Natural spoken Bangla (চলিত ভাষা), short sentences, no bookish words. Do not write "show". '
                'Only URLs, file names, code and numbers may stay in Latin characters.')
    return '"language":"english". Write "say" in clear conversational English; do not write "show".'


def build_system(language="english", seconds=60, style=""):
    scenes = "8 to 10" if seconds <= 45 else ("11 to 14" if seconds <= 75 else "14 to 18")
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
        chips = [_clip(x, 16) for x in (sc.get("chips") or [])[:4] if _clip(x, 16)] if isinstance(sc.get("chips"), list) else []
        if chips:
            n["chips"] = chips
        facts = [{"big": _clip(f.get("big"), 8), "small": _clip(f.get("small"), 22)} for f in (sc.get("facts") or [])[:3] if isinstance(f, dict) and _clip(f.get("big"), 8)] if isinstance(sc.get("facts"), list) else []
        if facts:
            n["facts"] = facts
        if _clip(sc.get("callout"), 30):
            n["callout"] = _clip(sc["callout"], 30)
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
                elif k == "shot":
                    row["url"] = _clip(r.get("url"), 200)
                    if not re.match(r"(?i)^https?://[^\s\"'<>]+$", row["url"]):
                        continue
                elif k == "chat":
                    row["messages"] = [{"from": "you" if str(x.get("from")).lower() in ("you", "user", "me") else "ai", "text": _clip(x.get("text"), 60)}
                                       for x in (r.get("messages") or [])[:4] if isinstance(x, dict) and _clip(x.get("text"), 60)]
                    if not row["messages"]:
                        continue
                elif k == "flow":
                    row["steps"] = [_clip(x, 22) for x in (r.get("steps") or [])[:4] if _clip(x, 22)]
                    if len(row["steps"]) < 2:
                        continue
                elif k == "chart":
                    bars = []
                    for b in (r.get("bars") or [])[:4]:
                        try:
                            bars.append({"label": _clip(b.get("label"), 14), "value": abs(float(str(b.get("value")).replace(",", "")))})
                        except (ValueError, AttributeError):
                            pass
                    if len(bars) < 2 or not max(x["value"] for x in bars):
                        continue
                    row.update(bars=bars, unit=_clip(r.get("unit"), 8))
                elif k == "terminal":
                    row.update(command=_clip(r.get("command"), 48), output=[_clip(x, 40) for x in (r.get("output") or [])[:4]])
                    if not row["command"]:
                        continue
                else:
                    row["text"] = _clip(r.get("text"), 70)
                rows.append(row)
            n["window"] = {"url": _clip(win.get("url"), 40), "tag": _clip(win.get("tag"), 12), "rows": rows}
        out["scenes"].append(n)
    if len(out["scenes"]) < 3:
        raise ValueError("storyboard has fewer than 3 usable scenes")
    return enrich_storyboard(out)


def parse_number(s):
    """'2.8K' -> ('2.8', 'K'), '$5' -> handled by prefix, '90%' -> ('90', '%'), '6,822' -> ('6822', '')."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(%|[KkMmBb](?![a-z])|[KMG]B|x|\+)?", str(s or "").replace(",", ""))
    if not m:
        return None, ""
    suf = m.group(2) or ""
    return m.group(1), (" " + suf if suf.endswith("B") and len(suf) == 2 else suf.upper() if suf in ("k", "m", "b") else suf)


def _phrases(say):
    parts = [p.strip(" ,;:") for p in re.split(r"[.!?\u0964]+", say or "") if len(p.split()) >= 2]
    out = []
    for p in parts:
        out.append(p if len(p) <= 34 else p[:34].rsplit(" ", 1)[0])
    return out


def enrich_storyboard(sb):
    """Safety net: no scene may end up with an empty window (the Bangla video had three of those). Anything missing is built from the
    narration or from the other scenes' titles, so the screen always has content."""
    plain = lambda t: re.sub(r"\*", "", t)
    for i, sc in enumerate(sb["scenes"]):
        ph = _phrases(sc["say"])
        win = sc.get("window") or {"url": "", "tag": "", "rows": []}
        rows = win.get("rows") or []
        t = sc["type"]
        if t == "stat":
            num, suf = parse_number(sc.get("number"))
            if num is None or (float(num) <= 1 and not suf):              # "1 pure Rust rewrite" is not a statistic
                sc["type"] = t = "step"
                sc["num"] = max([x.get("num", 0) for x in sb["scenes"]] or [0]) + 1
                if sc.get("caption"):
                    rows = [{"kind": "banner", "text": sc["caption"], "cue": ""}] + rows
        if t == "compare":
            ok = all(len((sc.get(side) or {}).get("items") or []) >= 2 for side in ("left", "right"))
            if not ok:                                                    # unusable comparison: show the narration as a checklist instead
                sc["type"] = t = "step"
                sc["num"] = max([x.get("num", 0) for x in sb["scenes"]] or [0]) + 1
                rows = [{"kind": "list", "items": ph[:4] or [plain(sc["title"][0])], "mode": "check", "cue": ""}]
        if t == "recap":
            items = [x for x in (sc.get("items") or []) if x]
            if len(items) < 3:
                prev = [plain(" ".join(x["title"])) for x in sb["scenes"][1:i] if x.get("title") and x["type"] != "recap"]
                items = (prev[-5:] + ph + items)[:5] if len(prev + ph) >= 3 else (prev + ph + items)
            sc["items"] = [_clip(x, 32) for x in items][:5]
        if t == "step":
            if len(rows) < 2 and not any(r["kind"] in ("list", "shot", "chat", "flow", "chart") for r in rows) and len(ph) >= 2:
                rows.append({"kind": "list", "items": ph[:3], "mode": "check", "cue": ""})
            if not rows and ph:
                rows.append({"kind": "text", "text": ph[0], "cue": ""})
        if t == "stat" and not rows and not sc.get("facts") and ph:       # never leave the lower half of a stat scene blank
            rows = [{"kind": "list", "items": ph[:3], "mode": "check", "cue": ""}]
        if t == "hook" and not rows and ph:
            rows.append({"kind": "banner", "text": ph[0].upper()[:40], "cue": ""})
        if rows or t in ("step", "hook"):                                 # (stat scenes get their window through `rows`)
            win["rows"] = rows
            sc["window"] = win
    return sb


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


def _share(text, lo, hi):
    letters = [c for c in text if c.isalpha()]
    return sum(lo <= c <= hi for c in letters) / len(letters) if letters else 0.0


def language_problem(sb, language):
    """None if the storyboard is in the requested language's own script, else a short description (e.g. Bangla written as Banglish)."""
    lang = (language or "").lower()
    say = " ".join(s["say"] for s in sb["scenes"])
    if lang in ("bangla", "bengali", "bn"):
        if _share(say, "\u0980", "\u09ff") < 0.7:
            return "the narration is not in Bengali script (it looks like Latin-letter 'Banglish')"
        titles = " ".join(" ".join(s["title"]) for s in sb["scenes"])
        if _share(titles, "\u0980", "\u09ff") < 0.35:
            return "the on-screen titles are not in Bengali script"
    if lang in ("hindi", "hinglish", "hi"):
        if _share(say, "\u0900", "\u097f") < 0.6:
            return "the narration is not in Devanagari script"
    return None


def generate_storyboard(idea, style="", language="english", seconds=60, complete_fn=None):
    complete_fn = complete_fn or avx_gemini.routed("heavy", language, 6000)
    system = build_system(language, seconds, style)
    user = f"Make the storyboard for this video idea:\n{idea.strip()[:4200]}"
    last_err = None
    for attempt in range(3):
        raw = complete_fn(system, user if attempt == 0 else user + f"\n\nYour last answer was rejected: {last_err}. Fix exactly that and output ONLY the JSON object.", max_tokens=6000)
        try:
            sb = validate_storyboard(parse_json_loose(raw), language)
            bad = language_problem(sb, language)
            if bad:
                last_err = bad
                continue
            return sb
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


def urls_in(text):
    out = []
    for u in re.findall(r"https?://[^\s)\]\"'<>]+", text or ""):
        u = u.rstrip(".,;:")
        if u not in out:
            out.append(u)
    return out


def ensure_shot(sb, source_text):
    """If the idea names a page and the writer used no screenshot, show the real page in the second scene."""
    if any(r["kind"] == "shot" for s in sb["scenes"] for r in (s.get("window") or {}).get("rows", [])):
        return
    urls = urls_in(source_text)
    target = next((s for s in sb["scenes"][1:] if s["type"] == "step"), None)
    if urls and target:
        win = target.get("window") or {"url": "", "tag": "", "rows": []}
        win["rows"] = [{"kind": "shot", "url": urls[0], "cue": ""}] + win["rows"]
        target["window"] = win


def capture_shots(av, sb, outdir, log=print):
    """Real screenshots for the "shot" rows. A page that blocks the robot, or cannot load, is simply left out - a block wall is
    never shown in a video."""
    import avx_prep
    import avx_safety
    rows = [(s, r) for s in sb["scenes"] for r in (s.get("window") or {}).get("rows", []) if r["kind"] == "shot"]
    if not rows:
        return 0
    from playwright.sync_api import sync_playwright
    done = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=av.find_browser(), headless=False if __import__("os").environ.get("DISPLAY") else True,
                                    args=["--no-sandbox", "--disable-gpu"])
        ctx = browser.new_context(viewport={"width": 640, "height": 900}, device_scale_factor=1.25)

        def guard_request(route):
            bad = route.request.is_navigation_request() and avx_safety.host_problem(route.request.url)
            route.abort() if bad else route.continue_()
        ctx.route("**/*", guard_request)
        for sc, row in rows:
            url = row["url"]
            if url not in done and len(done) < 4:
                done[url] = None
                page = ctx.new_page()
                try:
                    if avx_safety.host_problem(url):
                        raise RuntimeError("address not allowed")
                    r = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2500)
                    avx_prep.dismiss_consent(page)
                    bad = [b for b in avx_prep.detect_blockers(page, r.status if r else None) if "captcha" in b or "refuses" in b or "parked" in b]
                    if bad:
                        raise RuntimeError(bad[0])
                    height = min(2200, max(900, page.evaluate("document.documentElement.scrollHeight")))
                    name = f"shot{len(done)}.jpg"
                    page.screenshot(path=str(Path(outdir) / name), type="jpeg", quality=85, full_page=True,
                                    clip={"x": 0, "y": 0, "width": 640, "height": height})
                    done[url] = name
                except Exception as e:
                    log(f"    screenshot skipped for {url[:60]}: {str(e)[:90]}")
                finally:
                    page.close()
            row["file"] = done.get(url)
        browser.close()
    for sc in sb["scenes"]:
        win = sc.get("window")
        if win:
            win["rows"] = [r for r in win["rows"] if r["kind"] != "shot" or r.get("file")]
            shot = [r for r in win["rows"] if r["kind"] == "shot"]
            if shot:                                                    # the screenshot needs the room: at most one small row with it
                win["rows"] = shot[:1] + [r for r in win["rows"] if r["kind"] in ("banner", "status", "text")][:1]
                win["url"] = re.sub(r"^https?://", "", shot[0]["url"])[:40]
    return sum(1 for v in done.values() if v)


def run_animation(job, av, idea, opts, notify=print):
    """Whole animated video, voice first. `job` is an autovideo.Job (paths); returns the output path."""
    language = (opts.get("language") or "english").lower()
    seconds = int(opts.get("seconds") or 60)
    if isinstance(idea, dict):
        sb = validate_storyboard(idea, language)
    elif __import__("avx_llm").configured():
        notify("Designing the storyboard")
        sb = generate_storyboard(idea, opts.get("video_type", ""), language, seconds)
    else:
        raise RuntimeError("Animated videos need the Gemini key in the back end (it writes the storyboard).")
    if opts.get("theme") in THEME_NAMES:
        sb["theme"] = opts["theme"]
    job.work.mkdir(parents=True, exist_ok=True)
    hdir = job.work / "motion"
    hdir.mkdir(exist_ok=True)
    if not isinstance(idea, dict):
        ensure_shot(sb, idea)
    try:
        n = capture_shots(av, sb, hdir)
        if n:
            notify(f"📸 Captured {n} real page(s) to show in the video")
    except Exception as e:
        print(f"  (screenshots skipped: {str(e)[:120]})")
        for s in sb["scenes"]:
            if s.get("window"):
                s["window"]["rows"] = [r for r in s["window"]["rows"] if r["kind"] != "shot"]
    enrich_storyboard(sb)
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
