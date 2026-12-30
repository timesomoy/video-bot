"""
avx_director.py - the voice is made FIRST, then the screen is performed in real time, beat by beat, in step with it.

Why: in the old flow the robot performed a scene at its own pace and the editor then stretched/squeezed the footage to fit
the narration (speed ramps). That made the cursor ignore what the voice was saying, left long idle stretches, and the
speed changes looked laggy. Here every scene has a CUE SHEET built from the narration's word timings:

  * an ACTION (click, type, upload, scroll ...) starts so that it lands on the word that talks about it;
  * a POINT beat glides the real cursor to the on-page text the voice is mentioning and draws an underline under it
    while the word is spoken;
  * gaps are filled with purposeful activity (hover tour, small scrolls) instead of an idle pointer;
  * the video then plays at normal speed (no ramps) and each scene's voice starts exactly where the scene starts.

Everything is real input (real pointer, real wheel, real keys). The only things injected into the page are read-only
position queries and a click-through (pointer-events: none) underline overlay that is part of what the camera records.
"""
import re
import time
import random
from pathlib import Path

STOP = set("""the a an and or of to in on at for with your you it its this that these those is are be can will just then now from by
as we our us they them their here there into out up down over under more most very also so if but not no yes what when where why
how which who all any each every some one two three first next last right easy fast quick free best new use using used make made
get got lets let have has had was were been being does did done like want need take takes see look looks click clicks open opens
go goes going put puts way ways thing things really actually simple instantly""".split())
STOP_ACT = STOP | {"button", "link", "box", "field", "page", "icon", "tab", "menu"}

POINT_JS = r"""(word) => {
  const w = word.toLowerCase(), vw = innerWidth, vh = innerHeight;
  const esc = w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp('(^|[^a-z0-9])(' + esc + ')([^a-z0-9]|$)', 'i');
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let best = null, seen = 0;
  while (walker.nextNode() && seen < 6000) {
    seen++;
    const n = walker.currentNode, t = n.nodeValue;
    if (!t || t.length > 500 || t.length < w.length) continue;
    const m = re.exec(t);
    if (!m) continue;
    const el = n.parentElement;
    if (!el || /^(SCRIPT|STYLE|NOSCRIPT|OPTION|TEXTAREA)$/.test(el.tagName) || el.closest('#__av_hl')) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
    const start = m.index + m[1].length;
    const rg = document.createRange();
    rg.setStart(n, start); rg.setEnd(n, start + w.length);
    const r = rg.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.bottom < 70 || r.top > vh - 40 || r.right < 0 || r.left > vw - 10) continue;
    const fs = parseFloat(cs.fontSize) || 14;
    const score = fs + (/^H[1-3]$/.test(el.tagName) ? 14 : 0) + (el.closest('button,a,[role=button],label,summary') ? 8 : 0)
                  + (t.length < 80 ? 4 : 0) - Math.abs((r.top + r.bottom) / 2 - vh / 2) / 90;
    if (!best || score > best.score) best = {score, x: r.left, y: r.top, w: r.width, h: r.height, text: t.substr(start, w.length), fs: fs};
  }
  return best;
}"""

MARK_JS = r"""(a) => {
  let c = document.getElementById('__av_hl');
  if (!c) { c = document.createElement('div'); c.id = '__av_hl';
    c.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none';
    document.documentElement.appendChild(c); }
  const pad = 3, th = Math.max(4, Math.round(a.h * 0.13));
  const bg = document.createElement('div'), u = document.createElement('div');
  bg.style.cssText = 'position:fixed;pointer-events:none;border-radius:4px;opacity:0;transition:opacity .25s;left:' + (a.x - pad) + 'px;top:' + (a.y - 2) + 'px;width:' + (a.w + 2 * pad) + 'px;height:' + (a.h + 4) + 'px;background:' + a.color + '2a';
  u.style.cssText = 'position:fixed;pointer-events:none;border-radius:3px;width:0;opacity:1;transition:width .35s cubic-bezier(.2,.8,.2,1),opacity .3s;left:' + (a.x - pad) + 'px;top:' + (a.y + a.h - 1) + 'px;height:' + th + 'px;background:' + a.color;
  c.appendChild(bg); c.appendChild(u);
  requestAnimationFrame(() => { u.style.width = (a.w + 2 * pad) + 'px'; bg.style.opacity = '1'; });
  setTimeout(() => { u.style.opacity = '0'; bg.style.opacity = '0'; setTimeout(() => { u.remove(); bg.remove(); }, 400); }, a.ms);
}"""

CLEAR_JS = ("(() => { const c = document.getElementById('__av_hl'); if (!c) return; "
            "Array.from(c.children).forEach(e => { e.style.opacity = '0'; setTimeout(() => e.remove(), 260); }); })()")
UNDERLINE_COLOR = "#ff3366"


def norm(w):
    return re.sub(r"[^a-z0-9]", "", str(w).lower())


def label_text(a):
    if "click" in a:
        return a["click"]
    if "hover" in a:
        return a["hover"]
    if "type" in a:
        return a["type"][0]
    if "upload" in a:
        return a["upload"][0] + " upload photo image picture"
    if "verify" in a:
        return "verify confirm email inbox link confirmation"
    if "waitfor" in a:
        return a["waitfor"][0]
    return ""


LEAD_EST = {"click": 1.0, "hover": 0.9, "upload": 2.2, "scroll": 1.0, "press": 0.2, "wait": 0.0, "explore": 0.0, "verify": 3.5,
            "waitfor": 0.0, "goto": 3.0}


def lead_est(a):
    if "type" in a:
        return min(1.4, 0.9 + 0.04 * len(a["type"][1]))
    for k, v in LEAD_EST.items():
        if k in a:
            return v
    return 0.8


def act_anchor(a, words, after):
    """Time (in the voice's own clock) of the narration word that talks about this action, or None."""
    toks = {t for t in (norm(x) for x in re.split(r"\W+", label_text(a))) if len(t) >= 3 and t not in STOP_ACT}
    if not toks:
        return None
    for w, s, d in words:
        if s >= after and norm(w) in toks:
            return s
    return None


def make_beats(acts, words, D, max_points=5):
    """Cue sheet for one scene -> list of beats sorted by time (seconds after the narration starts):
       {"t", "kind": "act"|"point", "a" | "word", "dur"}."""
    beats, n = [], len(acts)
    anchors, last = [], -1.0
    for k, a in enumerate(acts):
        t = act_anchor(a, words, max(0.0, last + 0.4))
        if t is None:
            t = D * (0.10 + 0.60 * (k / max(1, n - 1))) if n > 1 else D * 0.22
        t = max(t, last + 0.5)
        anchors.append(t)
        last = t
        beats.append({"t": max(0.0, t - lead_est(a)), "kind": "act", "a": a, "anchor": t})
    # POINT beats: EVERY narration keyword is an attempt; the director tries it against the live page and only the ones
    # that really are on screen are visited (so a keyword that is not on the page does not use up a slot)
    taken = [(t - 0.9, t + 1.1) for t in anchors]
    seen, lastc = set(), -9.0
    for w, s, d in words:
        nw = norm(w)
        if len(nw) < 4 or nw in STOP or nw in seen or nw.isdigit():
            continue
        seen.add(nw)
        t = max(0.0, s - 0.45)
        if any(lo <= s <= hi for lo, hi in taken) or t - lastc < 0.45 or len(seen) > 18:
            continue
        beats.append({"t": t, "kind": "point", "word": nw, "dur": max(0.5, d)})
        lastc = t
    beats.sort(key=lambda b: (b["t"], 0 if b["kind"] == "act" else 1))
    return beats


class Director:
    """Executes cue sheets against a live Session. `av` is the autovideo module (real input, recorder, helpers)."""

    def __init__(self, av, sess, rec, events):
        self.av, self.sess, self.rec, self.events = av, sess, rec, events
        self.activity = 0
        self.last_voice_end = 0.0

    # -- pointing + underline ---------------------------------------------------------------------------------------
    def point(self, word, hold):
        av, sess, rec = self.av, self.sess, self.rec
        try:
            hit = sess.page.evaluate(POINT_JS, word)
        except Exception:
            hit = None
        if not hit:
            return False
        cx, cy = hit["x"] + min(hit["w"] * 0.5, 36), hit["y"] + hit["h"] * 0.55
        sess.mark("move")
        sx, sy = sess.point_at(cx, cy)
        self.events.append((rec.clock(), sx - sess.region[0], sy - sess.region[1], "look"))
        sess.mark("hold")
        print(f"    [{rec.clock():.1f}s] pointing at '{hit['text']}' while it is spoken")
        try:
            sess.page.evaluate(MARK_JS, {**{k: hit[k] for k in ("x", "y", "w", "h")}, "color": UNDERLINE_COLOR, "ms": int(max(0.9, min(2.2, hold + 0.7)) * 1000)})
        except Exception:
            pass
        return True

    def has(self, word):
        try:
            return bool(self.sess.page.evaluate(POINT_JS, word))
        except Exception:
            return False

    def guard(self):
        """Never record a block/captcha wall: if the page in front of the robot is one, stop right now (the job then falls back)."""
        import tempfile
        import avx_prep
        try:
            bad = [b for b in avx_prep.detect_blockers(self.sess.page) if ("captcha" in b or "refuses" in b or "parked" in b)]
        except Exception:
            return
        if bad:
            pv = avx_prep.grab_preview(self.sess.page, Path(tempfile.gettempdir()) / "avx_blocked_live.jpg")
            raise avx_prep.SiteBlocked(self.av.domain_of(self.sess.page.url) or "the website", "; ".join(bad), pv)

    def clear(self):
        try:
            self.sess.page.evaluate(CLEAR_JS)
        except Exception:
            pass

    # -- activity while waiting -------------------------------------------------------------------------------------
    def fill_until(self, t_abs, activity=True):
        av, sess, rec = self.av, self.sess, self.rec
        while True:
            gap = t_abs - rec.clock()
            if gap <= 0.12:
                return
            if activity and gap > 1.7:
                self.activity += 1
                try:
                    if self.activity % 3 == 0:                       # a small real scroll, if the page scrolls
                        pos, room = sess.scroll_state()
                        if room > 220 or pos > 220:
                            self.clear()
                            sess.scroll_by(random.choice([160, 200]) * (1 if room > 220 and (pos < 200 or random.random() < 0.7) else -1))
                            continue
                    av.explore(sess, rec, self.events, 1)            # hover tour: one more interesting spot
                    continue
                except Exception as e:
                    if type(e).__name__ == "FailSafeException":
                        raise
            av.drift(rec.clock, min(gap, 0.9))

    # -- one scene --------------------------------------------------------------------------------------------------
    def run_scene(self, i, sc, words, D, lead):
        """Returns the clock time at which the narration of this scene starts."""
        av, sess, rec = self.av, self.sess, self.rec
        starts_floor = self.last_voice_end + 0.05
        acts = list(sc.get("do", []))
        pre = []
        while acts and "goto" in acts[0]:                              # page loads happen BEFORE the voice starts
            pre.append(acts.pop(0))
        voice_at = {}
        if pre:                                                         # the narration starts as soon as the URL is entered
            sess.nav_hook = lambda: voice_at.setdefault("t", rec.clock() + 0.35)
        for a in pre:
            self.run_action(a)
        sess.nav_hook = None
        self.guard()
        v0 = voice_at.get("t") or (rec.clock() + (0.25 if pre else lead))
        v0 = max(v0, starts_floor)
        sess.mark("hold")
        beats = make_beats(acts, words, D)
        done, next_ok = 0, 0.0
        for b in beats:
            target = v0 + b["t"]
            if b["kind"] == "point":
                if rec.clock() > target + 0.9 or done >= 5:
                    continue                                           # late for this one (or enough pointing in this scene)
                if rec.clock() < next_ok:
                    continue
                if not self.has(b["word"]):                            # not on the page right now: costs no time at all
                    continue
            self.fill_until(target, activity=True)
            if b["kind"] == "act":
                if any(k in b["a"] for k in ("scroll", "goto", "click", "verify", "upload")):     # these move or change the page
                    self.clear()
                self.run_action(b["a"])
                sess.mark("hold")
            elif rec.clock() <= target + 0.9 and self.point(b["word"], b["dur"]):
                done += 1
                next_ok = rec.clock() + 1.0
        self.fill_until(v0 + D + av.TAIL, activity=True)
        self.guard()                                                  # a click may have led to a challenge page: stop, do not record it
        self.clear()
        self.last_voice_end = v0 + D
        return v0

    def run_action(self, a):
        av = self.av
        try:
            av.do_action(self.sess, a, self.rec, self.events)
        except Exception as e:
            if type(e).__name__ == "FailSafeException":
                raise
            print(f"    ! action {a} failed: {e}")
        self.sess.mark("hold")


def perform_sync(av, sess, rec, plan, voice):
    """voice = {"durs": [seconds per scene], "words": [[(word, start, dur), ...] per scene]}"""
    sess.clock = rec.clock
    logger = av.CursorLogger(rec.clock, sess.region)
    logger.start()
    starts, vstarts, events = [], [], []
    dr = Director(av, sess, rec, events)
    try:
        sess.mark("idle")
        av.mouse_move(*sess.content_center(), 0.6)
        time.sleep(0.35)
        for i, sc in enumerate(plan["scenes"]):
            print(f"  scene {i + 1}/{len(plan['scenes'])}: {sc['say'][:60]}")
            starts.append(rec.clock())
            vstarts.append(dr.run_scene(i, sc, voice["words"][i], voice["durs"][i], av.LEAD))
        time.sleep(0.25)
    finally:
        logger.stop()
    return {"marks": sess.marks, "starts": starts, "voice_starts": vstarts, "events": events, "total": rec.clock(),
            "cursor": logger.samples, "focus": sess.focus, "sync": True}
