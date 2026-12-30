# Free 24/7 video bot: Telegram + Cloudflare + GitHub (about 25 minutes, no credit card)

> A click-by-click version for beginners is in the online guide "Video Bot - Complete Setup Guide" (same steps, more detail).

## How it works

```
Telegram group / chat
   │  (menus, approvals, quotas, saved settings: instant)
   ▼
Cloudflare Worker  (worker/worker.js, free, always on)  ── D1 database: members, roles, settings, daily counters
   │  one encrypted "start" message per video
   ▼
GitHub Actions  (.github/workflows/make-video.yml)
   a brand-new Ubuntu machine for EVERY video:
   Xvfb virtual screen → real Chrome + real mouse/keyboard → Gemini writes the script (idea mode)
   → record → deep voice → edit → send the finished video to Telegram
   → the machine is destroyed.  Nothing is kept.
```

Why this and not something else (checked on 26 Nov 2026):

| Option | Verdict |
|---|---|
| **GitHub Actions + Cloudflare Workers** | Free, no card, a clean machine per video (the strongest "everything is removed" guarantee). **Used here.** |
| Oracle Cloud Always Free VM | Needs a card; the free ARM allowance was cut to 2 cores / 12 GB in June 2026; idle VMs can be reclaimed. Works with the included `Dockerfile` if you already have one. |
| Hugging Face Spaces | Docker Spaces now need a paid plan. |
| Your own PC | Works (Windows, as before), but not 24/7 and members would use your real machine. |

**Public repo, private content.** A public repository gets unlimited free runner minutes (4 CPU / 16 GB). Public repos show
workflow logs to everyone, so (1) the Worker sends each job **AES-256 encrypted**, (2) the job prints **nothing** to the
log unless you turn `DEBUG_LOGS` on, (3) all keys are GitHub/Cloudflare secrets. The finished video goes only to Telegram.
If you prefer a private repo, it works the same but is limited to 2,000 free minutes per month (about 300-400 videos).

## 0. First: rotate the keys you pasted

`env.example.env` in the zip you sent contained what looks like a **real Gemini API key**. Anything you put in a zip or a chat
can leak. Create a new key at https://aistudio.google.com/apikey and delete the old one. Do the same for a Telegram token if it was
ever in a file. In `.env` the model must be an **ID** (`gemini-4-hydrogen`), not the display name `Gemini 4 Hydrogen`
(the new code normalises it, but use the ID anyway).

## 1. Telegram bot

1. In Telegram open **@BotFather** → `/newbot` → copy the **token**.
2. Open **@userinfobot** → copy **your numeric id** (you are the admin).
3. Add the bot to your group. Members only need to send `/video <idea>` in the group, or talk to the bot privately
   (private chat has the full button menu).

## 2. GitHub

1. Create a **public** repository (for example `video-bot`) and upload this whole folder (do **not** upload a `.env`).
2. Repo → *Settings → Secrets and variables → Actions → New repository secret*:

| Secret | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the BotFather token |
| `GEMINI_API_KEY` | your **new** Gemini key |
| `PAYLOAD_KEY` | run `python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"` and paste the output (keep a copy: the Worker needs the same value) |
| `DONE_SECRET` | a random **hex** string, e.g. `python -c "import secrets;print(secrets.token_hex(24))"` (the Worker needs the same value) |
| `DONE_URL` | `https://videobot.YOUR-SUBDOMAIN.workers.dev/done` (you get the real address in step 3) |

3. Create the token the Worker uses to start jobs: *GitHub → Settings → Developer settings → Fine-grained tokens → Generate*:
   only this repository, permission **Actions: Read and write**. Copy it.
4. Optional repository *variables*: `GEMINI_MODEL`, `BLOCKED_HOSTS` (comma separated sites to never open), `DEBUG_LOGS=1` (only while testing).

## 3. Cloudflare Worker (free account, no card)

```bash
cd worker
npm install -g wrangler
wrangler login
wrangler d1 create videobot              # copy the database_id it prints into wrangler.toml
wrangler d1 execute videobot --remote --file=schema.sql
# edit wrangler.toml: GITHUB_REPO, ADMIN_IDS (your id), DEFAULT_LIMIT, MAX_ACTIVE
wrangler secret put TELEGRAM_BOT_TOKEN
wrangler secret put WEBHOOK_SECRET       # random HEX text only (letters a-f and digits): Telegram rejects other symbols
wrangler secret put DONE_SECRET          # SAME value as the GitHub secret
wrangler secret put GITHUB_TOKEN         # the fine-grained token from step 2.3
wrangler secret put PAYLOAD_KEY          # SAME value as the GitHub secret
wrangler secret put SETUP_KEY            # random hex text, used once below
wrangler deploy                          # prints https://videobot.<you>.workers.dev
```

Then open `https://videobot.<you>.workers.dev/setup?key=<SETUP_KEY>` once. It connects Telegram to the Worker. Put the Worker address
(`.../done`) into the `DONE_URL` GitHub secret. Send `/start` to your bot: you should see the menu.

Free-plan limits that matter: Worker 100,000 requests/day, D1 100,000 row-writes/day (every menu tap is one write), GitHub public
repo unlimited minutes. Cloudflare KV was **not** used because its free plan allows only 1,000 writes/day.

## 4. Using it

* New people message the bot and wait. You get a message with **Approve / Block** buttons. `/members`, `/limit <id> <n>`, `/stats`,
  `/block <id>` are admin commands. Members get `DEFAULT_LIMIT` videos per UTC day; admins are unlimited; one video per person
  at a time; `MAX_ACTIVE` videos at once for everybody.
* **Buttons** (they appear where the phone keyboard is): 🎨 Template (10 looks), 🗣 Voice (male/female + depth), 📐 Formats
  (tap several), 💬 Captions, 🧩 Frame, 📦 Extras, **✍️ Video type**, 📊 My status.
* **✍️ Video type**: pick a preset or describe it in simple words ("calm tutorials for grandparents, slow and clear, about 50 s").
  It is saved and used for **every** video until you change or clear it.
* Send an **idea in plain words** → Gemini writes the script first (using your video type), then the robot records. Or send a full
  script (see `PROMPT_TEMPLATE.txt`). Send photos first if the video should upload one.
* In a script you can add `Template: neon`, `Depth: 3`, `Outputs: vertical, instagram`, `Captions: box`, `Frame: tablet`.
  They apply to that one video and override the saved buttons.

New robot actions (in scripts, or written by Gemini):

| Tag | What the robot does |
|---|---|
| `[type Message \| hello] [press enter]` | real typing into any chat/text box |
| `[upload Upload photo]` | real click on the upload button/drop-zone; the chosen photo is handed to the file chooser (your photo, or a built-in sample) |
| `[type Email \| {email}]` `[type Password \| {password}]` | a throw-away mail.tm address and a generated password, typed with the real keyboard |
| `[verify]` / `[type Code \| {code}]` | waits for the confirmation e-mail, opens its link / types its one-time code |

Use sign-up demos only on services that allow disposable e-mail. Many sites block data-centre IPs or ask for a captcha;
the robot does not try to bypass captchas, phone checks or payments.


## 4b. Use your existing agency group topic

A topic link like `https://t.me/c/4427319619/98/99` means: chat id `-1004427319619` (`-100` + the first number), topic id `98`.
In `worker/wrangler.toml` set `ALLOWED_CHAT_ID = "-1004427319619"` and `ALLOWED_THREAD_ID = "98"`, run `wrangler deploy` again and open `/setup?key=...` again.

* The bot then serves **only that topic** (plus private chats) and answers **inside the topic** (never in General).
* Members of that group are approved automatically (`AUTO_APPROVE_GROUP = "1"`); admins get a message with a Block button.
* In the topic: `/video <idea>` or reply to a bot message. `TOPIC_PLAIN_TEXT = "1"` makes every message in the topic an idea
  (the bot must then be a group admin, or have privacy mode off in BotFather).
**Buttons that stay in the topic.** After deploying, an admin sends `/panel` once inside the topic: the main buttons (New video, Template,
Voice, Formats, Captions, Frame, Video type, Extras, My status, Help) then stay at the bottom for everybody. When someone opens a
sub-menu (for example Template) they get their **own** keyboard (it is "selective", only they see it) and their choices are saved per person;
other people's keyboards do not change. Ordinary chat in the topic never starts a video. `/menu` brings a person's keyboard back.
* **Existing bot:** reuse it only if it is the old video bot (stop the old program first). If it does other agency work, create a new bot:
  pointing a webhook at this Worker switches off whatever that bot does now.


## 4c. Version 5.1: rehearsal, synchronised recording, own accounts, animated explainers

**What changed in the screen demos**
* **Rehearsal first.** Before recording, the robot follows the script once in the background: every page, button, field and upload is
  tried, results are timed, and anything blocked (captcha, "verify you are human", access denied, parked domain, login wall) is
  reported. The report goes to Gemini, which rewrites the script around what really works (up to 2 rewrites). Steps that still fail are
  removed. If the very first page is unusable you get a clear message instead of a useless video. Captchas are never bypassed.
* **Own account.** If a feature needs an account, the rehearsal signs up first (temp mail, generated password) and the recording starts
  already signed in. Accounts are kept per website (encrypted, in your D1 database) and re-used next time. If your script itself contains
  a sign-up flow (`{email}`, `{password}`, `[verify]`), the video shows that flow with a fresh account instead.
* **Voice first, performed in real time.** The voice is made before recording; every click/type/upload is scheduled on the word that talks
  about it, the cursor glides to on-screen words the voice mentions and underlines them, gaps are filled with hovering/scrolling, and the
  video plays at normal speed (no speed ramps = no stutter).
* Recording at 720p (smoother on the free machine), no more "unsupported command-line flag" bar, Instagram output uses the same laptop layout.
* New script tag `[waitfor Download | 25]` (wait until a result text appears) and plain-English "Wait for the download button".

**New video kind: animated explainer.** In the bot: `🎞 Video kind` -> Animated explainer, `🌐 Language` -> English / Bangla / Hindi,
`🎨 Template` then lists 4 themes. Gemini writes a storyboard (JSON) from a fixed library of components; the voice is made first; Chrome
renders the animation frame by frame; small sound effects are generated. No image/video AI is needed for this style. Output: vertical 1080x1920.

**To update an existing setup**
1. GitHub: upload all changed files of the new zip (at least `autovideo.py`, every `avx_*.py`, `xinput_linux.py`, `requirements.txt`,
   `fonts/`, `.github/workflows/make-video.yml`).
2. Cloudflare: copy `worker/worker.js` and `worker/schema.sql` over yours (keep your `wrangler.toml`), run
   `wrangler d1 execute videobot --remote --file=schema.sql` once (adds the `accounts` table), then `wrangler deploy`.
3. Nothing else: the same secrets are used. `DONE_URL` and `DONE_SECRET` now also let the runner store its own accounts.


## 4d. Version 6: smooth video, one-panel UI, topics, music, rollback

* **Smoothness fixed.** Cause: smooth scrolling had been switched off (each mouse-wheel notch jumped about 100 px in one frame) and the
  camera re-framed in steps. Now: smooth scrolling on with an eased cadence, calmer pointer travel, a camera built from smooth curves that
  is clamped so the pointer is ALWAYS inside the view, and sub-pixel cursor drawing. Measured on a scroll-heavy test page: scroll step per
  frame 120 px -> 30 px (jerk 120 -> 6), 0 zoom jumps (was 125 frames), pointer visible in 100% of frames. Run `tests/smooth_probe.py`
  to measure on your own machine.
* **Instagram sizes.** `instagram` is now 3:4 (1080x1440, matches the profile grid), `instagram45` is the classic 4:5 (1080x1350),
  `vertical` 9:16 is for Reels/Stories/TikTok.
* **One panel instead of changing keyboards.** `/settings` (or the ⚙️ button) opens ONE message with buttons that is edited in place:
  no refresh problem, no stream of "Saved" messages (taps show a tiny toast). Each video has ONE status message that is edited while the
  machine works. A static keyboard (🎬 New video, ⚙️ Settings, 🔥 Auto topic) never changes. After deploying, send `/start` (private) or
  `/panel` (admin, in the topic) once so the old keyboard is replaced.
* **Video kinds.** Settings > the first button chooses the kind: Real browser demo (mouse + keyboard) or Animated explainer. New
  categories are one registry entry in `worker/worker.js` (`KINDS`) and one function in `avx_job.py` (`@kind("name")`).
* **Auto topics.** Settings > Topic: Tech news, New GitHub repos, New AI models, New websites & tools. Press 🔥 Auto topic: the runner
  gathers fresh items from free public sources (Hacker News, GitHub search, Hugging Face trending, RSS, Product Hunt), Gemini picks the
  best one that was not covered before and builds the idea. Admins can add genres ("web-theme: free website theme prompts websites");
  custom genres also use Gemini with Google Search grounding (has its own quota; keep it to one call per video).
* **Music.** Settings > Music: auto / none / lo-fi / upbeat / tech / ambient / corporate / your own file (`music/custom.mp3` in the repo).
  The tracks are generated by the bot (original, no licensing problems), fade in/out and duck under the voice. Business accounts on
  Instagram should avoid commercial/trending songs (muting risk): use these, Meta's Sound Collection, or "No music" and add a trending
  sound inside Instagram yourself.
* **Rollback (admin only).** `/versions` lists the last commits: tap one and every job runs that version. `/rollback` goes one step
  back, `/latest` returns to the newest. The video code is rolled back; the workflow file itself and the Worker are not: for the
  Worker use `wrangler rollback` (or the Cloudflare dashboard > Deployments).

**Update steps**: upload the changed files to GitHub (`autovideo.py`, all `avx_*.py`, `.github/workflows/make-video.yml`, `requirements.txt`);
copy `worker/worker.js` and `worker/schema.sql`, run `wrangler d1 execute videobot --remote --file=schema.sql` then `wrangler deploy`.

## 5. What is removed, and what protects the group

* Every video runs on a fresh GitHub machine, in a fresh Chrome profile, on its own virtual screen; the machine is destroyed after the
  job. Photos are re-encoded and live only inside that machine. The member's text is encrypted in transit and not logged.
* Before a browser opens, `avx_safety.py` rejects scripts that point at localhost, private/internal addresses, `file:` /
  `javascript:` links, credentials in the URL, or text that looks like a key/token/card number; and it caps length, scenes and actions.
  A 25-minute hard limit stops stuck jobs. Add more blocked sites with `BLOCKED_HOSTS`.
* Members only get the bot's menu; they never see your keys. The Gemini key exists only as a GitHub secret.
* GitHub's rules still apply to you as the repository owner: this is personal, moderate use. If many people start using it
  heavily, expect throttling, or move the same `Dockerfile` to a small paid server.

## 6. Running on your own computer / a server (optional)

```bash
pip install -r requirements.txt
python autovideo.py templates sheet.png          # preview all 10 templates
python autovideo.py job payload.json             # one video in a throw-away sandbox (Linux: starts its own Xvfb)
xvfb-run -a -s "-screen 0 1920x1080x24" python autovideo.py make    # the classic commands also work on Linux
```

Windows keeps working as before (`check`, `make`, `queue`, `bot`).

## 7. What was and was not tested

Tested here with a real browser, a real virtual screen, real mouse/keyboard events and ffmpeg: Linux port, typing in a chat box,
photo upload, sign-up + verification flow (with a mocked mailbox), all 10 templates, one-line subtitles (fuzz test: 400 scripts × 4 styles),
voice depth (measured), the full job in the sandbox (and that it left nothing behind), the Telegram menus/roles/quotas (mocked
Telegram), payload encryption between JavaScript and Python, and the Gemini client (mocked: 3 response shapes, fallback, rate-limit).

**Not tested, because my environment has no internet:** the real Telegram API, a real GitHub Actions run, a real Cloudflare deploy,
the live Gemini API, the live edge-tts voice and the live mail.tm service. Expect to fix small things on the first real run:
set `DEBUG_LOGS=1`, send one test idea, and read the Actions log.
I measured the voice but could not listen to it: try the four **Voice** levels and tell me which one you like.


## Update to build 7.0

1. On GitHub, open your repository, choose **Add file > Upload files**, and drag in EVERYTHING inside the unzipped `v7` folder
   (including the `.github`, `fonts` and `worker` folders). Commit. Uploading only some files is what left the old video code running before.
2. **Settings > Secrets and variables > Actions > Secrets**: keep your existing secrets and add any backup keys you have, with these exact names:
   `GROQ_API_KEY` (most useful: fast, generous, and gives exact subtitle timing), `ZAI_API_KEY`, `OPENROUTER_API_KEY`, then optionally
   `OVH_API_KEY`, `MODELSCOPE_API_KEY`, `KILO_API_KEY`, `REQUESTY_API_KEY`, `COHERE_API_KEY`.
   `KADO_API_KEY` and `CHEAPLLM_API_KEY` work too, but they are unknown resellers that can read your prompts: better left out.
3. **Actions > check-ai-keys > Run workflow**, open the run: each key shows OK or FAIL, plus the natural voice.
4. Make one video. The status message must end with **build 7.0**. If it doesn't, step 1 did not take.

The Cloudflare Worker did not change in this build. To go back to the previous version use `/rollback` in Telegram.

What changed: natural Gemini voice (classic voice as backup; `GEMINI_TTS=0` as a repository variable switches it off), backup AI providers,
block walls are detected while recording, auto topics fall back to an animated video when every site blocks the robot, the first website
is loaded before recording starts, and animated videos gained real page screenshots, chat/flow/chart/terminal visuals and fuller layouts.
