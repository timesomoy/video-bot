"""
avx_job.py - ONE video, start to finish, inside a throw-away sandbox.

    python autovideo.py job payload.json          (this is what the GitHub Actions workflow / the Docker image runs)

payload.json (written by the Telegram front end, see worker/worker.js):
{
  "id": "job-123", "chat_id": 123456, "thread_id": null, "user": "alice",
  "mode": "idea" | "script",
  "text": "plain-language idea, or a full script",
  "options": {"template":"neon","depth":2,"outputs":["vertical","instagram"],"captions":"pill","frame":"laptop",
              "video_type":"fast tips for beginners, friendly","language":"English","seconds":40,"gender":"male"},
  "files": [{"file_id":"...","name":"photo.jpg"}]        # images the member sent, for [upload ...]
}

Sandbox guarantees (the point of this file):
  * everything lives in ONE temp directory + one private browser profile + one private virtual screen;
  * the temp directory, the profile, the downloaded images, the recordings and the browser are deleted in a `finally`;
  * a hard time limit kills a stuck job;
  * the result is sent to Telegram and nothing is kept (on GitHub Actions the whole machine is destroyed afterwards as well).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

BUILD = "7.0"                                                          # shown under every finished video
JOB_TIMEOUT = int(os.environ.get("AUTOVIDEO_JOB_TIMEOUT", "1500"))        # seconds
SCREEN = os.environ.get("AUTOVIDEO_SCREEN", "1280x720x24")      # 720p: lighter for the machine (smoother capture) and larger text in the final window
IMG_OK = {".jpg", ".jpeg", ".png", ".webp"}


def redact(text):
    t = str(text)
    names = ["TELEGRAM_BOT_TOKEN", "AUTOVIDEO_AI_KEY", "GITHUB_TOKEN"] + [k for k in os.environ if k.endswith(("_API_KEY", "_TOKEN"))]
    for k in names:
        v = os.environ.get(k)
        if v and len(v) > 7:
            t = t.replace(v, "***")
    return re.sub(r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b", "***", t)


class Sandbox:
    """Private temp dir + (on Linux without a display) a private Xvfb virtual screen. Everything is removed on exit."""

    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="avjob_"))
        self.xvfb = None
        self.wm = None

    def __enter__(self):
        if os.name != "nt" and not os.environ.get("DISPLAY"):
            for n in range(90, 140):
                if not Path(f"/tmp/.X11-unix/X{n}").exists():
                    self.xvfb = subprocess.Popen(["Xvfb", f":{n}", "-screen", "0", SCREEN, "-nolisten", "tcp", "-ac"],
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                    os.environ["DISPLAY"] = f":{n}"
                    for _ in range(50):
                        if Path(f"/tmp/.X11-unix/X{n}").exists():
                            break
                        time.sleep(0.1)
                    break
            if shutil.which("openbox") and self.xvfb:
                self.wm = subprocess.Popen(["openbox"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                time.sleep(0.8)
        return self

    def __exit__(self, *exc):
        for p in (self.wm, self.xvfb):
            if p:
                try:
                    os.killpg(os.getpgid(p.pid), 9)
                except Exception:
                    pass
        if self.xvfb:
            os.environ.pop("DISPLAY", None)
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _download_files(av, files, dest):
    """Images the member sent in Telegram -> re-encoded JPEGs (no metadata, max 1920 px). Anything else is ignored."""
    out = []
    for i, f in enumerate(files or []):
        try:
            info = av.tg_call("getFile", {"file_id": f["file_id"]})
            if int(info.get("file_size") or 0) > 10_000_000:
                continue
            ext = Path(info["file_path"]).suffix.lower()
            if ext not in IMG_OK:
                continue
            url = f"{av.tg_base()}/file/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{info['file_path']}"
            raw = dest / f"in_{i}{ext}"
            with urllib.request.urlopen(url, timeout=60) as r:
                raw.write_bytes(r.read(10_000_001))
            from PIL import Image
            im = Image.open(raw).convert("RGB")
            im.thumbnail((1920, 1920))
            clean = dest / f"photo_{i + 1}.jpg"
            im.save(clean, "JPEG", quality=92)
            raw.unlink(missing_ok=True)
            out.append(clean)
        except Exception as e:
            print(f"  (could not use image {i + 1}: {type(e).__name__})")
    return out


def _say(av, payload, text):
    """A normal (new) Telegram message. Used sparingly: the script text, the final files. Progress goes to ONE edited message."""
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not payload.get("chat_id"):
        print("  >>", text)
        return
    av.tg_say(payload["chat_id"], payload.get("thread_id"), text)


class Status:
    """ONE Telegram message that is edited in place while the job runs (no stream of messages in the chat)."""

    def __init__(self, av, payload, title="🎬 Making your video"):
        self.av, self.p, self.title = av, payload, title
        self.mid = payload.get("status_message_id")
        self.steps = []                       # [text, done]
        self.last_push, self.dirty = 0.0, False
        self.live = bool(os.environ.get("TELEGRAM_BOT_TOKEN") and payload.get("chat_id"))

    def render(self, footer=""):
        shown = self.steps[-7:]
        lines = [self.title] + [("✅ " if d else "⏳ ") + t for t, d in shown]
        return "\n".join(lines + ([footer] if footer else []))[:3800]

    def _push(self, text, force=False):
        if not self.live:
            print("  >>", text.replace("\n", " | "))
            return
        now = time.time()
        if not force and now - self.last_push < 1.3:                  # Telegram allows about 1 edit per second per chat
            self.dirty = True
            return
        self.last_push, self.dirty = now, False
        try:
            if self.mid:
                self.av.tg_call("editMessageText", {"chat_id": self.p["chat_id"], "message_id": self.mid, "text": text})
            else:
                params = {"chat_id": self.p["chat_id"], "text": text}
                if self.p.get("thread_id"):
                    params["message_thread_id"] = self.p["thread_id"]
                self.mid = self.av.tg_call("sendMessage", params).get("message_id")
        except Exception as e:
            if "not modified" not in str(e).lower():
                print("  (status update skipped:", redact(e)[:100], ")")

    def stage(self, text):
        """Start a new stage (the previous one is ticked)."""
        if self.steps:
            self.steps[-1][1] = True
        self.steps.append([text, False])
        self._push(self.render())

    def finish(self, text, ok=True):
        for st in self.steps:
            st[1] = True if ok else st[1]
        self._push(self.render(("" if ok else "") + text), force=True)


def post_covered(av, genre_key, title, url):
    """Tell the front end which topic was used, so the next auto video picks something new."""
    base, secret = os.environ.get("DONE_URL", ""), os.environ.get("DONE_SECRET", "")
    if not (base and secret):
        return
    try:
        req = urllib.request.Request(re.sub(r"/done/?$", "", base) + "/covered", data=json.dumps({"genre": genre_key, "title": title, "url": url}).encode(),
                                     method="POST", headers={"content-type": "application/json", "x-done-secret": secret, "user-agent": "videobot-runner/1.0"})
        urllib.request.urlopen(req, timeout=20).read()
    except Exception:
        pass


# --------------------------------------------------------------------------------------------------------------------
# VIDEO KINDS: each kind is one function  (av, payload, opts, text, status, sandbox) -> av.Job.  Add a new category by writing
# a function and registering it here (and one line in worker/worker.js KINDS).
# --------------------------------------------------------------------------------------------------------------------
KIND_RUNNERS = {}


def kind(name):
    def deco(fn):
        KIND_RUNNERS[name] = fn
        return fn
    return deco


@kind("animation")
def run_animated_explainer(av, payload, opts, text, status, sb):
    import avx_motion
    import avx_safety
    if avx_safety.SECRETISH.search(text) or len(text) > 4000:
        raise RuntimeError("That text looks like it contains a key/password/card number, or is too long.")
    urls = avx_motion.urls_in(text)
    if urls and "SOURCE NOTES" not in text:
        import avx_research
        notes = avx_research.fetch_notes({"url": urls[0], "title": "", "summary": ""})
        if notes:
            text += "\n\nSOURCE NOTES (facts you may use; do not invent other numbers or claims):\n" + notes
    job = av.Job("video", brief_text="")
    av.NOTIFY = status.stage
    job.set_options({"outputs": ["vertical"], "music": opts.get("music"), "music_level": opts.get("music_level")})
    sbjson = None
    if text.lstrip().startswith("{"):
        try:
            sbjson = json.loads(text)
        except Exception:
            sbjson = None
    avx_motion.run_animation(job, av, sbjson or text, opts, notify=status.stage)
    return job


@kind("screen")
def run_screen_demo(av, payload, opts, text, status, sb):
    generated = False
    import avx_gemini
    import avx_llm
    import avx_safety
    if payload.get("mode", "script") == "idea" or (avx_llm.configured() and not avx_gemini.looks_like_script(text) and text):
        if avx_llm.configured():
            status.stage("Writing the script")
            try:
                text = avx_gemini.generate_script(text, style=opts.get("video_type", ""), language=opts.get("language") or "English",
                                                  seconds=int(opts.get("seconds") or 40), uploads=len(payload.get("files") or []))
            except Exception as e:
                raise RuntimeError("Gemini could not write the script: " + redact(e)[:300])
            payload["_script_text"] = text
            generated = True
        elif not avx_gemini.looks_like_script(text):
            raise RuntimeError("That looks like an idea, but no Gemini key is configured in the back end. Send a full script instead, or ask the admin to add GEMINI_API_KEY.")
    problems = avx_safety.validate_script(text)
    if problems:
        raise RuntimeError("I can't run that script:\n- " + "\n- ".join(problems))
    job = av.Job("video", brief_text=text)
    job.skip_editor = generated
    job.idea = payload.get("text", "")
    av.NOTIFY = status.stage                                         # rehearsal progress -> the one status message
    job.force_gender = (opts.get("gender") or "").lower() or None
    job.set_options({k: v for k, v in opts.items() if k in ("template", "depth", "outputs", "captions", "frame", "caption_words", "prep",
                                                           "video_type", "language", "seconds", "music", "music_level")})
    job.assets = _download_files(av, payload.get("files"), sb.dir) if os.environ.get("TELEGRAM_BOT_TOKEN") else [Path(p) for p in payload.get("local_files", [])]
    status.stage("Preparing")
    av.preflight()
    av.run_job(job)
    return job


def run_payload(payload, send=True):
    import autovideo as av
    import avx_gemini
    import avx_llm
    av.load_env()
    opts = dict(payload.get("options") or {})
    started = time.time()
    status = Status(av, payload, "🎞 Making your animated video" if opts.get("kind") == "animation" else "🎬 Making your video")
    if payload.get("chat_id") and not os.environ.get("TELEGRAM_BOT_TOKEN"):
        # without the token nothing can be delivered: fail loudly instead of building a video that is thrown away
        print("JOB FAILED: TELEGRAM_BOT_TOKEN is empty - add it as a GitHub *secret* (Settings > Secrets and variables > Actions > Secrets).")
        return False
    with Sandbox() as sb:
        av.OUT = sb.dir / "out"
        av.WORK = av.OUT / "_work"
        av.PLANS = av.OUT / "plans"
        for d in (av.OUT, av.WORK, av.PLANS):
            d.mkdir(parents=True, exist_ok=True)

        def on_alarm(signum, frame):
            raise TimeoutError(f"the job took longer than {JOB_TIMEOUT // 60} minutes and was stopped")
        if hasattr(signal, "SIGALRM"):
            signal.signal(signal.SIGALRM, on_alarm)
            signal.alarm(JOB_TIMEOUT)
        topic, blocked = None, []
        try:
            import avx_prep
            text = (payload.get("text") or "").strip()
            k = opts.get("kind") or "screen"
            ranked, job = None, None
            if payload.get("mode") == "auto":                             # ---- topic button: research something new first
                import avx_research
                g = avx_research.resolve_genre(payload.get("genre"))
                status.stage(f"Researching: {g.get('label', 'new topics')}")
                search_fn = avx_gemini.search if (g.get("custom") and avx_gemini.configured()) else None      # grounded search is Gemini-only
                complete_fn = (lambda s, u: avx_llm.complete(s, u, task="light", max_tokens=700, temperature=0.3)) if avx_llm.configured() else None
                ranked = avx_research.research_ranked(g, payload.get("avoid") or [], k, complete_fn, search_fn, notify=lambda m: print("  ", m))
            runner = KIND_RUNNERS.get(k) or KIND_RUNNERS["screen"]
            for cand in (ranked[:4] if ranked else [None]):
                if cand is not None:
                    if any(av.domain_of(cand["url"]) == b.domain for b in blocked):
                        continue                                          # same site as one that already blocked us
                    topic = cand
                    status.stage("Topic: " + cand["title"][:70])
                    notes = avx_research.fetch_notes(cand)
                    text = avx_research.make_idea(cand, k, notes)
                    payload["text"], payload["mode"] = text, "idea"
                    payload.pop("_script_text", None)
                try:
                    job = runner(av, payload, opts, text, status, sb)
                    break
                except avx_prep.SiteBlocked as e:
                    blocked.append(e)
                    if cand is None:
                        raise                                              # a prompt written by the member: tell them (with a preview)
                    status.stage(f"{e.domain} blocks the robot, trying another topic")
            if job is None and ranked and blocked and k == "screen" and avx_llm.configured():
                cand = ranked[0]                                       # last resort: no website needed
                topic = cand
                status.stage("Websites are blocked, making an animated video instead")
                text = avx_research.make_idea(cand, "animation", avx_research.fetch_notes(cand))
                payload["text"], payload["mode"] = text, "idea"
                payload.pop("_script_text", None)
                job = KIND_RUNNERS["animation"](av, payload, dict(opts, kind="animation"), text, status, sb)
            if job is None:
                raise blocked[0] if blocked else RuntimeError("no usable topic was found")
            status.stage("Sending the video")
            # deliver
            files = [p for p in job.outs.values() if p.exists()]
            extras = set(opts.get("extras") or [])
            if send and os.environ.get("TELEGRAM_BOT_TOKEN") and payload.get("chat_id"):
                big = []
                for p in files:
                    try:
                        if not av.tg_send_file(payload["chat_id"], payload.get("thread_id"), p, caption=p.stem.replace("video_", "")):
                            big.append(p)
                    except Exception as e:
                        print(f"  (could not send {p.name}: {redact(e)[:120]})")
                        big.append(p)
                if "transcript" in extras and job.transcript.exists():
                    av.tg_send_file(payload["chat_id"], payload.get("thread_id"), job.transcript, caption="transcript")
                if "script" in extras and payload.get("_script_text"):
                    _say(av, payload, "📝 Script\n" + payload["_script_text"][:3500])
                if big:
                    _say(av, payload, "Some files were too big for Telegram: " + ", ".join(x.name for x in big))
            else:
                keep = Path(payload.get("keep_dir") or "out_video")
                keep.mkdir(parents=True, exist_ok=True)
                for p in files + ([job.transcript] if job.transcript.exists() else []):
                    shutil.copy(p, keep / p.name)
                print("  results copied to", keep)
            if topic:
                post_covered(av, (payload.get("genre") or {}).get("key", ""), topic["title"], topic["url"])
            ver = os.environ.get("AVX_VERSION", "")[:7]
            m, sec = divmod(int(time.time() - started), 60)
            status.finish(f"✅ Ready in {m}m {sec:02d}s" + f"  ·  build {BUILD}" + (f" ({ver})" if ver else "") + "\n🧹 This session was deleted.")
            return True
        except BaseException as e:
            import avx_prep
            if isinstance(e, avx_prep.SiteBlocked):                       # not an error of ours: a notice with a small preview, no video, quota refunded
                payload["_refund"] = True
                auto = payload.get("mode") in ("idea",) and bool(payload.get("genre"))
                if auto:
                    doms = ", ".join(dict.fromkeys(b.domain for b in blocked)) or e.domain
                    note = (f"🚫 The topics I found are on websites that block automated browsers ({doms}).\nTry 🔥 Auto topic again in a few minutes, pick another genre, "
                            "or switch Settings → Video kind → Animated explainer (it needs no website).")
                else:
                    note = (f"🚫 {e.domain} blocks automated browsers ({e.reason}).\nI did not make a video, and this one does not count against your daily limit.\n"
                            "Send another website or tool for the same idea, or switch Settings → Video kind → Animated explainer (no website needed).")
                pv = e.preview if (e.preview and Path(e.preview).exists()) else None
                if pv and status.live:
                    try:
                        av.tg_call("sendPhoto", {"chat_id": payload["chat_id"], "caption": "What the robot saw: " + e.domain,
                                                 **({"message_thread_id": payload["thread_id"]} if payload.get("thread_id") else {})},
                                   files={"photo": (Path(pv).name, Path(pv).read_bytes(), "image/jpeg")})
                    except Exception as ex2:
                        print("  (preview not sent:", redact(ex2)[:100], ")")
                status.finish(note, ok=False)
                print("HANDLED: site blocked -", e)
                return True
            msg = redact(e)
            print("JOB FAILED:", msg)
            payload["_refund"] = True
            status.finish("❌ " + msg[:900] + "\n🧹 Session closed and deleted. This one does not count against your daily limit.", ok=False)
            return False
        finally:
            if hasattr(signal, "SIGALRM"):
                signal.alarm(0)


def decrypt_payload(b64, key_b64):
    """AES-256-GCM, layout iv(12) + ciphertext + tag, exactly what worker.js (WebCrypto) produces."""
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(b64.strip())
    return json.loads(AESGCM(base64.b64decode(key_b64.strip())).decrypt(raw[:12], raw[12:], None).decode("utf-8"))


def cmd_job(path, encrypted=False):
    if encrypted:                                           # GitHub Actions: payload arrives encrypted (the repo may be public)
        payload = decrypt_payload(Path(path).read_text(encoding="utf-8"), os.environ["PAYLOAD_KEY"])
    else:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    ok = run_payload(payload)
    if payload.get("uid") and os.environ.get("DONE_URL") and os.environ.get("DONE_SECRET"):
        try:                                                # tell the front end this member's job is over (frees their slot)
            req = urllib.request.Request(os.environ["DONE_URL"], data=json.dumps({"uid": payload["uid"], "refund": bool(payload.get("_refund")) or not ok}).encode(), method="POST",
                                         headers={"content-type": "application/json", "x-done-secret": os.environ["DONE_SECRET"],
                                                  "user-agent": "videobot-runner/1.0 (+github-actions)"})   # Python's default UA is often blocked by Cloudflare (error 1010)
            urllib.request.urlopen(req, timeout=20).read()
            print("  (told the front end this job is over)")
        except Exception as e:
            print(f"  ! could not call DONE_URL: {redact(e)[:160]} (the front end frees the slot by itself after a minute or two)")
    sys.exit(0 if ok else 1)
