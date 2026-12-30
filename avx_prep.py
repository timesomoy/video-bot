"""
avx_prep.py - the REHEARSAL. Before anything is recorded, the robot follows the script once in the background (same real
Chrome, same virtual screen, nothing recorded) and finds out what is really possible:

  * does every page open? is it blocked (captcha / "verify you are human" / access denied / parked domain)?
  * does every button, field and upload control in the script exist, and does it work?
  * how long do results take to appear? which texts are really on the page?
  * does the feature need an account? If yes it signs up BEFORE the video (throw-away mail.tm mailbox, generated password),
    keeps its own account per website, and the recording then starts already signed in (same browser profile).

The outcome is a PREP REPORT. If something cannot be done, the report goes to the script-writer AI (Gemini), which rewrites the
script around what really works; the rehearsal runs again (max 2 rewrites). Whatever still fails is removed from the final plan,
and if the very first page is unusable the job stops with a clear message instead of making a useless video.

The robot never tries to defeat captchas, phone checks, or payment walls: it reports them and the script is rewritten.
"""
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

CAPTCHA_FRAMES = re.compile(r"challenges\.cloudflare\.com|google\.com/recaptcha|hcaptcha\.com|arkoselabs|funcaptcha|geetest", re.I)
CAPTCHA_TEXT = re.compile(r"verify you are human|are you (?:a )?human|are you a robot|i'?m not a robot|just a moment|checking your browser|"
                          r"attention required|press (?:&|and) hold|unusual traffic|security check|verifying you are human|"
                          r"enable javascript and cookies to continue|pardon our interruption|confirm you are a human", re.I)
BLOCK_TEXT = re.compile(r"access denied|access to this page has been denied|forbidden|request blocked|you have been blocked|sorry, you have been blocked|"
                        r"not available in your (?:country|region)|error 1020|error 1015|error 1010|error 1006|why have i been blocked|"
                        r"the request could not be satisfied|automated (?:access|queries|requests)|bot(?:s)? (?:are|is) not allowed|"
                        r"unusual activity from your|your ip (?:address )?(?:has been|is) (?:blocked|banned)|403 forbidden|reference #[0-9a-f.]+|"
                        r"you don'?t have permission to access|blocked by network security|whoa there,? pardner|unsupported (?:web ?)?browser|"
                        r"(?:your )?browser is not supported|too many requests|temporarily (?:blocked|restricted)|suspected (?:bot|automated)|please complete the security check", re.I)
PARKED_TEXT = re.compile(r"this domain (?:is|may be) for sale|buy this domain|domain is parked|parked (?:free|domain)|hugedomains|sedo\.com", re.I)
LOGIN_WALL = re.compile(r"(?:sign ?in|log ?in|sign ?up|create (?:an )?account|register) (?:to|for|first|required)|"
                        r"you (?:must|need to|have to) (?:be )?(?:log|sign)|please (?:log|sign) ?in", re.I)
CONSENT_BTN = re.compile(r"^(accept( all)?( cookies)?|allow( all)?( cookies)?|agree|i agree|got it|ok(ay)?|accept & continue|continue)$", re.I)
SIGNUP_WORDS = re.compile(r"^(sign ?up( free)?|create (?:an )?account|register|get started( free)?|start (?:for )?free|try (?:it )?free|join( now| free)?)$", re.I)
SUBMIT_WORDS = re.compile(r"^(sign ?up|create( account)?|register|continue|next|submit|get started|join|start|log ?in|sign ?in)$", re.I)
LOGIN_WORDS = re.compile(r"^(log ?in|sign ?in)$", re.I)
RESULT_WORDS = re.compile(r"download|save|export|copy|done|result|ready|share|finished|complete", re.I)

SNAP_JS = r"""() => { const out = [], seen = new Set(); const vh = innerHeight;
  for (const e of document.querySelectorAll('a,button,[role=button],input[type=submit],h1,h2,h3,label,summary')) {
    const r = e.getBoundingClientRect(); if (r.width < 8 || r.height < 8 || r.bottom < 0 || r.top > vh * 2.5) continue;
    const cs = getComputedStyle(e); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const t = (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
    if (t && t.length < 70 && !seen.has(t)) { seen.add(t); out.push(t); } if (out.length >= 45) break; }
  return out; }"""

BODY_JS = "() => (document.body ? document.body.innerText : '').slice(0, 6000)"
FRAMES_JS = "() => Array.from(document.querySelectorAll('iframe')).map(f => f.src || '').join(' ')"
FORM_JS = r"""() => { const vis = e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
  return r.width > 20 && r.height > 12 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const f = e => ({type: (e.type || '').toLowerCase(), name: (e.name || '') + ' ' + (e.id || ''), ph: (e.placeholder || '') + ' ' + (e.getAttribute('aria-label') || ''),
                   ml: e.maxLength || 0, ac: e.autocomplete || ''});
  return Array.from(document.querySelectorAll('input,textarea')).filter(vis).map(f); }"""


class PrepError(RuntimeError):
    """The site cannot be used for this video at all (blocked, captcha on the first page, unreachable ...)."""


class SiteBlocked(PrepError):
    """A website refuses the robot (captcha / access denied / parked). .preview = a small screenshot of what the robot saw."""

    def __init__(self, domain, reason, preview=None):
        super().__init__(f"{domain} blocks automated browsers: {reason}")
        self.domain, self.reason, self.preview = domain, reason, preview


def grab_preview(page, path):
    """Small JPEG of the page exactly as the robot sees it (for the notice to the member)."""
    try:
        page.screenshot(path=str(path), type="jpeg", quality=62)
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((720, 720))
        im.save(path, "JPEG", quality=70)
        return Path(path)
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------------------------
# the automation's own accounts (one per website), kept encrypted in the Worker's database; local file as fallback
# ------------------------------------------------------------------------------------------------------------------
class AccountStore:
    def __init__(self):
        done = os.environ.get("DONE_URL", "")
        self.base = re.sub(r"/done/?$", "", done) if done else ""
        self.secret = os.environ.get("DONE_SECRET", "")
        self.key = os.environ.get("PAYLOAD_KEY", "")
        self.local = Path(tempfile.gettempdir()) / "avx_accounts.json"

    def _crypt(self, obj=None, blob=None):
        import base64
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        k = AESGCM(base64.b64decode(self.key))
        if blob is None:
            iv = os.urandom(12)
            return base64.b64encode(iv + k.encrypt(iv, json.dumps(obj).encode(), None)).decode()
        raw = base64.b64decode(blob)
        return json.loads(k.decrypt(raw[:12], raw[12:], None).decode())

    def _req(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                     headers={"content-type": "application/json", "x-done-secret": self.secret, "user-agent": "videobot-runner/1.0"})
        return json.loads(urllib.request.urlopen(req, timeout=20).read().decode() or "{}")

    def get(self, domain):
        try:
            if self.base and self.secret and self.key:
                r = self._req("GET", "/accounts?domain=" + domain)
                if r.get("blob"):
                    return self._crypt(blob=r["blob"])
                return None
        except Exception:
            pass
        try:
            return json.loads(self.local.read_text()).get(domain)
        except Exception:
            return None

    def put(self, domain, acct):
        try:
            if self.base and self.secret and self.key:
                self._req("POST", "/accounts", {"domain": domain, "blob": self._crypt(acct)})
                return
        except Exception:
            pass
        try:
            d = json.loads(self.local.read_text()) if self.local.exists() else {}
            d[domain] = acct
            self.local.write_text(json.dumps(d))
        except Exception:
            pass


# ------------------------------------------------------------------------------------------------------------------
# page helpers (Playwright is allowed to click here: nothing is recorded during the rehearsal)
# ------------------------------------------------------------------------------------------------------------------
def snapshot(page):
    try:
        return page.evaluate(SNAP_JS)
    except Exception:
        return []


def detect_blockers(page, status=None):
    """List of short blocker strings for the page as it is now. A challenge/block page is short and says so in plain words; a long normal page
    that merely mentions the word "captcha" is NOT a blocker."""
    out = []
    try:
        body = page.evaluate(BODY_JS)
        frames = page.evaluate(FRAMES_JS)
        title = page.title()
    except Exception:
        return ["the page did not load"]
    short = len(body.strip()) < 3500
    head = f"{title}\n{body[:700]}"
    if (short and CAPTCHA_FRAMES.search(frames)) or (short and CAPTCHA_TEXT.search(head)):
        out.append("a human-verification (captcha) challenge is shown")
    if (status and status >= 400) or BLOCK_TEXT.search(head) and short:
        out.append(f"the site refuses automated access (HTTP {status or 'blocked'})")
    if PARKED_TEXT.search(body[:1500]) or (len(body.strip()) < 60 and not out):
        out.append("the page is empty or a parked/for-sale domain")
    if LOGIN_WALL.search(body[:2500]):
        out.append("the page asks to sign in / sign up first")
    return out


def dismiss_consent(page):
    for _ in range(2):
        try:
            for role in ("button", "link"):
                loc = page.get_by_role(role, name=CONSENT_BTN)
                for i in range(min(loc.count(), 3)):
                    el = loc.nth(i)
                    if el.is_visible():
                        el.click(timeout=2500)
                        page.wait_for_timeout(500)
                        return True
        except Exception:
            pass
    return False


def locate(page, text):
    for loc in (page.get_by_role("link", name=text), page.get_by_role("button", name=text), page.get_by_text(text),
                page.get_by_placeholder(text), page.get_by_label(text)):
        try:
            for i in range(min(loc.count(), 6)):
                el = loc.nth(i)
                if el.is_visible():
                    return el
        except Exception:
            continue
    return None


def first_field(page, kinds=("textarea", "input[type=search]", "input[type=email]", "input[type=text]", "input:not([type])", "[contenteditable=true]")):
    for sel in kinds:
        try:
            loc = page.locator(sel)
            for i in range(min(loc.count(), 6)):
                el = loc.nth(i)
                if el.is_visible():
                    return el
        except Exception:
            continue
    return None


def candidates(page, text, n=8):
    """Visible texts that look like what the script meant (for the report)."""
    words = [w for w in re.split(r"\W+", text.lower()) if len(w) >= 3]
    snap = snapshot(page)
    scored = sorted(snap, key=lambda t: -sum(w in t.lower() for w in words))
    return scored[:n]


# ------------------------------------------------------------------------------------------------------------------
# automatic sign-up / log-in (heuristic; honest about failure)
# ------------------------------------------------------------------------------------------------------------------
def _click_named(page, pattern):
    for role in ("button", "link"):
        try:
            loc = page.get_by_role(role, name=pattern)
            for i in range(min(loc.count(), 4)):
                el = loc.nth(i)
                if el.is_visible():
                    el.click(timeout=4000)
                    page.wait_for_timeout(1200)
                    return True
        except Exception:
            continue
    return False


def _fill_form(page, email, password, name):
    """Fill whatever sign-up/login fields are visible. Returns the list of things filled."""
    filled = []
    try:
        fields = page.evaluate(FORM_JS)
    except Exception:
        return filled
    inputs = page.locator("input,textarea")
    vis = []
    for i in range(min(inputs.count(), 40)):
        el = inputs.nth(i)
        try:
            if el.is_visible():
                vis.append(el)
        except Exception:
            pass
    for el, f in zip(vis, fields):
        t, blob = f["type"], (f["name"] + " " + f["ph"]).lower()
        try:
            if t == "password":
                el.fill(password)
                filled.append("password")
            elif t == "email" or "email" in blob or "e-mail" in blob:
                el.fill(email)
                filled.append("email")
            elif t in ("text", "") and re.search(r"first.?name|given", blob):
                el.fill(name.split()[0])
                filled.append("first name")
            elif t in ("text", "") and re.search(r"last.?name|family|surname", blob):
                el.fill(name.split()[-1])
                filled.append("last name")
            elif t in ("text", "") and re.search(r"name|user", blob):
                el.fill(name.replace(" ", "").lower() + str(int(time.time()) % 1000))
                filled.append("name")
            elif t == "checkbox" and re.search(r"agree|terms|accept|privacy", blob + " "):
                el.check(timeout=1500)
                filled.append("consent box")
        except Exception:
            continue
    try:                                                          # "I agree" checkboxes without a name
        boxes = page.get_by_role("checkbox")
        for i in range(min(boxes.count(), 3)):
            if boxes.nth(i).is_visible() and not boxes.nth(i).is_checked():
                boxes.nth(i).check(timeout=1500)
                filled.append("consent box")
    except Exception:
        pass
    return filled


def _logged_in(page):
    try:
        body = page.evaluate(BODY_JS)
        links = " | ".join(snapshot(page)).lower()
    except Exception:
        return False
    out = re.search(r"log ?out|sign ?out|my account|account settings|dashboard|profile|workspace|new project|upload", links)
    still = re.search(r"\b(sign ?up|log ?in|sign ?in|create account)\b", links)
    return bool(out) and not (still and not re.search(r"log ?out|sign ?out", links))


def _verify_email(page, mailbox, notes):
    msg = mailbox.wait_message(timeout=75)
    if not msg:
        notes.append("no confirmation e-mail arrived within 75 s")
        return False
    if msg.get("code"):                                            # a one-time code?
        try:
            boxes = page.locator("input[maxlength='1']")
            if boxes.count() >= 4:
                for i, ch in enumerate(msg["code"][:boxes.count()]):
                    boxes.nth(i).fill(ch)
            else:
                fld = first_field(page, ("input[autocomplete=one-time-code]", "input[name*=code i]", "input[placeholder*=code i]", "input[type=text]", "input[type=tel]", "input:not([type])"))
                if fld:
                    fld.fill(msg["code"])
            _click_named(page, SUBMIT_WORDS)
            page.wait_for_timeout(2500)
            notes.append("typed the e-mailed code")
            return True
        except Exception:
            pass
    if msg.get("link"):
        try:
            page.goto(msg["link"], wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            notes.append("opened the confirmation link")
            return True
        except Exception as e:
            notes.append(f"the confirmation link did not open ({type(e).__name__})")
    return False


def auto_signup(sess, domain, start_url, mailbox, notes):
    """Try to create an account on `domain`. Returns {"email","password"} on success, else None (reason in notes)."""
    page = sess.page
    mailbox.create()
    email, password = mailbox.address, mailbox.password
    name = "Alex Parker"
    try:
        if not detect_blockers(page) or True:
            dismiss_consent(page)
        if not page.get_by_role("textbox").count() or not _fill_probe(page):
            if not _click_named(page, SIGNUP_WORDS):
                notes.append("could not find a Sign up / Get started button")
                return None
        for step in range(4):                                     # multi-step forms: fill, continue, repeat
            blk = detect_blockers(page)
            if any("captcha" in b for b in blk):
                notes.append("sign-up is protected by a captcha (not bypassed)")
                return None
            if re.search(r"continue with (google|apple|github|microsoft)|sign up with (google|apple|github)", page.evaluate(BODY_JS)[:1500], re.I) and not _fill_probe(page):
                notes.append("only social log-in (Google/Apple/GitHub) is offered")
                return None
            filled = _fill_form(page, email, password, name)
            if not filled:
                break
            if not _click_named(page, SUBMIT_WORDS):
                try:
                    page.keyboard.press("Enter")
                except Exception:
                    pass
            page.wait_for_timeout(2500)
            if "email" in filled and re.search(r"verify|confirm|check your (e-?mail|inbox)|we(?:'ve| have) sent|enter the code", page.evaluate(BODY_JS)[:2500], re.I):
                _verify_email(page, mailbox, notes)
                break
        for _ in range(3):                                         # onboarding screens: skip/continue
            if _logged_in(page):
                break
            if not _click_named(page, re.compile(r"^(skip|skip for now|maybe later|continue|next|get started|done|finish)$", re.I)):
                break
        if _logged_in(page):
            notes.append("signed up and logged in")
            return {"email": email, "password": password}
        notes.append("sign-up did not end in a logged-in page")
    except Exception as e:
        notes.append(f"sign-up error: {type(e).__name__}")
    return None


def _fill_probe(page):
    try:
        return any(f["type"] in ("password", "email") or "email" in (f["name"] + f["ph"]).lower() for f in page.evaluate(FORM_JS))
    except Exception:
        return False


def auto_login(sess, acct, notes):
    page = sess.page
    try:
        dismiss_consent(page)
        if not _fill_probe(page):
            if not _click_named(page, LOGIN_WORDS):
                return False
        filled = _fill_form(page, acct["email"], acct["password"], "Alex Parker")
        if "password" not in filled:                               # email first, password on the next screen
            _click_named(page, SUBMIT_WORDS)
            page.wait_for_timeout(1800)
            filled = _fill_form(page, acct["email"], acct["password"], "Alex Parker")
        _click_named(page, SUBMIT_WORDS)
        page.wait_for_timeout(3000)
        if _logged_in(page):
            notes.append("logged in with the saved account")
            return True
    except Exception:
        pass
    return False


# ------------------------------------------------------------------------------------------------------------------
# the rehearsal
# ------------------------------------------------------------------------------------------------------------------
def _goto(page, url, rep):
    t0 = time.time()
    status = None
    try:
        r = page.goto(url if re.match(r"(?i)^https?://", url) else "https://" + url, wait_until="domcontentloaded", timeout=35000)
        status = r.status if r else None
        try:
            page.wait_for_load_state("load", timeout=12000)
        except Exception:
            pass
    except Exception as e:
        rep["ok"] = False
        rep["note"] = f"the page did not open ({type(e).__name__})"
        return
    page.wait_for_timeout(1500)
    dismiss_consent(page)
    bl = detect_blockers(page, status)
    rep["load_s"] = round(time.time() - t0, 1)
    rep["url"] = page.url
    rep["title"] = page.title()[:80]
    if bl:
        rep["blockers"] = bl
        rep["ok"] = not any(("captcha" in b or "refuses" in b or "parked" in b) for b in bl)
        rep["note"] = "; ".join(bl)
    else:
        rep["ok"] = True


def _dry_action(sess, a, mailbox_state, domain, report):
    """Run one action with Playwright. Returns a result dict."""
    page = sess.page
    rep = {"action": a, "ok": True}
    t0 = time.time()
    try:
        if "goto" in a:
            _goto(page, a["goto"], rep)
        elif "click" in a:
            el = locate(page, a["click"])
            if el is None:
                rep.update(ok=False, note=f"'{a['click']}' not found", candidates=candidates(page, a["click"]))
            else:
                before = page.url
                el.scroll_into_view_if_needed(timeout=3000)
                el.click(timeout=6000)
                page.wait_for_timeout(1800)
                dismiss_consent(page)
                bl = detect_blockers(page)
                if bl:
                    rep["blockers"] = bl
                    if any("captcha" in b or "refuses" in b for b in bl):
                        rep.update(ok=False, note="; ".join(bl))
                rep["url"] = page.url
        elif "hover" in a:
            el = locate(page, a["hover"])
            if el is None:
                rep.update(ok=False, note=f"'{a['hover']}' not found", candidates=candidates(page, a["hover"]))
            else:
                el.hover(timeout=4000)
        elif "type" in a:
            label, text = a["type"]
            el = locate(page, label) or first_field(page)
            if el is None:
                rep.update(ok=False, note=f"input '{label}' not found", candidates=candidates(page, label))
            else:
                real = sess.fill(text)
                el.click(timeout=4000)
                el.fill(real) if el.evaluate("e => e.tagName !== 'DIV'") else page.keyboard.insert_text(real)
        elif "press" in a:
            page.keyboard.press(a["press"])
            page.wait_for_timeout(1500)
        elif "upload" in a:
            label = a["upload"][0]
            el = locate(page, label)
            sess.uploaded = False
            before = set(snapshot(page))
            if el is not None:
                try:
                    el.click(timeout=5000)
                except Exception:
                    pass
                for _ in range(20):
                    if sess.uploaded:
                        break
                    page.wait_for_timeout(150)
            if not sess.uploaded:
                try:
                    page.locator("input[type=file]").first.set_input_files(str(sess.assets[0]))
                    sess.uploaded = True
                except Exception:
                    pass
            if not sess.uploaded:
                rep.update(ok=False, note="no way to upload a file was found on this page", candidates=candidates(page, label))
            else:
                t1 = time.time()                                   # how long until a RESULT appears?
                seen_result = None
                while time.time() - t1 < 25:
                    page.wait_for_timeout(700)
                    new = [t for t in snapshot(page) if t not in before]
                    hit = [t for t in new if RESULT_WORDS.search(t)]
                    if hit:
                        seen_result = hit[0]
                        break
                rep["result_after_s"] = round(time.time() - t1, 1) if seen_result else None
                rep["result_text"] = seen_result
                rep["new_texts"] = [t for t in snapshot(page) if t not in before][:10]
                if not seen_result:
                    rep["note"] = "upload worked but no result/download text appeared within 25 s"
        elif "waitfor" in a:
            label, secs = a["waitfor"]
            t1 = time.time()
            found = False
            while time.time() - t1 < min(float(secs), 30):
                try:
                    if page.get_by_text(re.compile(re.escape(label), re.I)).first.is_visible():
                        found = True
                        break
                except Exception:
                    pass
                page.wait_for_timeout(500)
            rep["waited_s"] = round(time.time() - t1, 1)
            if not found:
                rep.update(ok=False, note=f"'{label}' never appeared (waited {rep['waited_s']} s)", candidates=snapshot(page)[:8])
        elif "verify" in a:
            notes = []
            ok = _verify_email(page, sess.mailbox(), notes)
            rep.update(ok=ok, note="; ".join(notes))
        elif "scroll" in a:
            rep["scrollable"] = page.evaluate("document.documentElement.scrollHeight - innerHeight") > 150
            if not rep["scrollable"]:
                rep.update(ok=False, note="this page does not scroll")
    except Exception as e:
        rep.update(ok=False, note=f"{type(e).__name__}: {str(e)[:100]}")
    rep["secs"] = round(time.time() - t0, 1)
    return rep


def uses_signup(plan):
    return any(("{email}" in json.dumps(a) or "{password}" in json.dumps(a) or "verify" in a) for sc in plan["scenes"] for a in sc.get("do", []))


def rehearse(av, plan, assets, accounts, profile, signup_scripted, shot_path=None):
    """-> report dict. Uses one throw-away Chrome session (kept profile) so the recording can reuse cookies."""
    report = {"ok": True, "fatal": None, "issues": [], "scenes": [], "pages": {}, "account": None, "notes": []}
    first_url = next((a["goto"] for sc in plan["scenes"] for a in sc.get("do", []) if "goto" in a), None)
    domain = av.domain_of(first_url) if first_url else ""
    with av.Session(assets=assets, profile=profile, keep_profile=True) as sess:
        sess.clock = None
        state = {}
        saved = accounts.get(domain) if (domain and not signup_scripted) else None
        for i, sc in enumerate(plan["scenes"]):
            srep = {"i": i + 1, "say": sc["say"][:90], "results": []}
            for a in sc.get("do", []):
                if "explore" in a or "wait" in a and "waitfor" not in a:
                    continue
                r = _dry_action(sess, a, state, domain, report)
                srep["results"].append(r)
                if "goto" in a and not r["ok"] and shot_path and not report.get("preview"):
                    pv = grab_preview(sess.page, shot_path)
                    report["preview"] = str(pv) if pv else None
                if "url" in r:
                    report["pages"][r["url"]] = {"title": r.get("title", ""), "texts": snapshot(sess.page)[:30]}
                if "goto" in a and r["ok"] and not signup_scripted and domain and not report["account"] and not state.get("auth_tried"):
                    state["auth_tried"] = True
                    if saved:
                        if auto_login(sess, saved, report["notes"]):
                            report["account"] = {"domain": domain, "status": "logged in (saved account)"}
                            r["blockers"] = []
                        else:                                                       # saved account no longer works: start the page over
                            sess.page.goto(r.get("url") or first_url, wait_until="domcontentloaded", timeout=30000)
                            sess.page.wait_for_timeout(1200)
                # a login wall after an action = this feature needs an account: sign up now, before the video
                bl = r.get("blockers") or []
                if any("sign in" in b for b in bl) and not signup_scripted and domain and not report["account"]:
                    notes = []
                    acct = auto_signup(sess, domain, r.get("url") or first_url, sess.mailbox(), notes)
                    report["notes"] += notes
                    if acct:
                        r["blockers"] = [b for b in bl if "sign in" not in b]          # solved: not a problem any more
                        accounts.put(domain, acct)
                        report["account"] = {"domain": domain, "status": "signed up before the video", "email": acct["email"]}
                        sess.page.goto(first_url, wait_until="domcontentloaded", timeout=30000)
                        sess.page.wait_for_timeout(1500)
                    else:
                        report["issues"].append(f"{domain} needs an account but automatic sign-up failed ({'; '.join(notes)[:160]})")
            report["scenes"].append(srep)
    # issues + verdict
    for srep in report["scenes"]:
        for r in srep["results"]:
            if not r["ok"]:
                msg = f"Scene {srep['i']}: {_describe(r['action'])} failed - {r.get('note', 'unknown')}"
                if r.get("candidates"):
                    msg += f". Visible on the page instead: {', '.join(r['candidates'][:6])}"
                report["issues"].append(msg)
            elif r.get("blockers") and "goto" in r["action"] and r["blockers"]:
                report["issues"].append(f"Scene {srep['i']}: {'; '.join(r['blockers'])} at {r.get('url', '')[:60]}")
            if r.get("result_after_s") is not None:
                report["notes"].append(f"Scene {srep['i']}: the result appeared {r['result_after_s']} s after the upload ('{r.get('result_text')}')")
    first = next((r for s in report["scenes"] for r in s["results"] if "goto" in r["action"]), None)
    if first and not first["ok"]:
        report["fatal"] = first.get("note") or "the first page cannot be used"
        report["fatal_domain"] = domain
    report["ok"] = not report["issues"]
    return report


def _describe(a):
    k = next(iter(a))
    v = a[k]
    return f"{k} {v if not isinstance(v, list) else ' | '.join(map(str, v))}"[:80]


def report_text(report, limit=3200):
    lines = []
    lines.append("RESULT: everything in the script worked." if report["ok"] else "RESULT: problems found.")
    for i in report["issues"]:
        lines.append("- " + i)
    for n in report["notes"]:
        lines.append("- note: " + n)
    if report.get("account"):
        lines.append(f"- account: {report['account']['status']}")
    for url, pg in list(report["pages"].items())[:4]:
        lines.append(f"- page {url[:70]} ('{pg.get('title', '')}') shows: {', '.join(pg.get('texts', [])[:18])}")
    return "\n".join(lines)[:limit]


# ------------------------------------------------------------------------------------------------------------------
# script <-> plan, and the prepare() loop used by autovideo.run_job
# ------------------------------------------------------------------------------------------------------------------
def action_tag(a):
    k = next(iter(a))
    v = a[k]
    if k == "goto":
        return f"[goto {v}]"
    if k in ("click", "hover"):
        return f"[{k} {v}]"
    if k == "type":
        return f"[type {v[0]} | {v[1]}]"
    if k == "upload":
        return f"[upload {v[0]}" + (f" | {v[1]}" if v[1] else "") + "]"
    if k == "waitfor":
        return f"[waitfor {v[0]} | {int(v[1])}]"
    if k == "verify":
        return "[verify]"
    return f"[{k} {v}]"


def plan_to_script(plan):
    head = [f"Video: {plan.get('title', 'Video')}"]
    for key, label in (("tag", "Tag"), ("part", "Part")):
        if plan.get(key):
            head.append(f"{label}: {plan[key]}")
    for k, v in (plan.get("meta") or {}).items():
        head.append(f"{k.capitalize()}: {v}")
    body = [" ".join(action_tag(a) for a in sc.get("do", [])) + " || " + sc["say"] for sc in plan["scenes"]]
    return "\n".join(head + body)


def prune_failed(plan, report):
    """Remove the actions that failed in the last rehearsal (they cannot work on the day either)."""
    bad = {(s["i"] - 1, json.dumps(r["action"], sort_keys=True)) for s in report["scenes"] for r in s["results"] if not r["ok"]}
    out = 0
    for i, sc in enumerate(plan["scenes"]):
        keep = [a for a in sc.get("do", []) if (i, json.dumps(a, sort_keys=True)) not in bad]
        out += len(sc.get("do", [])) - len(keep)
        sc["do"] = keep
    return out


def prepare(job, plan, max_rewrites=2):
    """-> (plan, profile or None). Rehearse, rewrite the script if needed, sign up if needed."""
    import autovideo as av
    import avx_gemini
    if not any("goto" in a for sc in plan["scenes"] for a in sc.get("do", [])):
        return plan, None
    assets = av.ensure_assets(job)
    accounts = AccountStore()
    signup = uses_signup(plan)
    profile = None
    report = None
    for rnd in range(max_rewrites + 1):
        shutil.rmtree(profile, ignore_errors=True) if profile else None
        profile = Path(tempfile.mkdtemp(prefix="avx_prep_profile_"))
        av.NOTIFY(f"🔎 Rehearsal {rnd + 1}: checking every page, button and upload before recording ...")
        report = rehearse(av, plan, assets, accounts, profile, signup, shot_path=job.work / "blocked.jpg")
        (job.work / "prep_report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
        print("  prep report:\n    " + report_text(report).replace("\n", "\n    "))
        if report["ok"]:
            break
        if report["fatal"]:                                       # the very first page is unusable: stop at once (no pretending, no blabbering)
            break
        if rnd < max_rewrites and __import__("avx_llm").configured():
            av.NOTIFY(f"🛠 Found {len(report['issues'])} problem(s); asking the script writer to rewrite the script around what works ...")
            try:
                new_text = avx_gemini.revise_script(plan_to_script(plan), report_text(report), idea=getattr(job, "idea", ""),
                                                    style=job.opt("video_type", ""), language=job.opt("language") or "English",
                                                    seconds=int(job.opt("seconds") or 40), uploads=len(getattr(job, "assets", [])))
                urls = av.URL_RE.findall(new_text)
                hints = av.collect_page_hints(urls) if urls else {}
                new_plan = av.plan_builtin(new_text, hints)
                av.repair_plan(new_plan, hints)
                new_plan.setdefault("meta", {}).update(plan.get("meta") or {})
                plan = new_plan
                job.plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
                signup = uses_signup(plan)
                continue
            except Exception as e:
                print(f"  (rewrite skipped: {str(e)[:140]})")
        break
    if report["fatal"]:
        shutil.rmtree(profile, ignore_errors=True)
        raise SiteBlocked(report.get("fatal_domain") or "the website", report["fatal"], Path(report["preview"]) if report.get("preview") else None)
    dropped = prune_failed(plan, report) if not report["ok"] else 0
    if dropped:
        av.NOTIFY(f"⚠️ {dropped} step(s) could not be verified and were removed from the video:\n- " + "\n- ".join(report["issues"][:4]))
    job.plan.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    if report.get("account"):
        av.NOTIFY("👤 Account ready: " + report["account"]["status"])
    if signup:                                                    # the video shows the sign-up itself: record from a clean profile
        shutil.rmtree(profile, ignore_errors=True)
        profile = None
    return plan, profile
