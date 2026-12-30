// worker.js - the Telegram front end (Cloudflare Workers, free plan).
//
// UI design (v6): ONE settings panel (inline buttons) that is EDITED IN PLACE when you tap, so the chat stays clean and there is
// no keyboard to "refresh"; taps answer with a tiny toast ("Saved") instead of a message. One status message per video is edited
// while the machine works. A static 3-button keyboard (never changes) opens the panel / starts a video / starts an auto-topic video.
//
// Secrets (wrangler secret put ...): TELEGRAM_BOT_TOKEN, WEBHOOK_SECRET, DONE_SECRET, GITHUB_TOKEN, PAYLOAD_KEY, SETUP_KEY
// Vars (wrangler.toml): GITHUB_REPO, GITHUB_REF, WORKFLOW_FILE, ADMIN_IDS, DEFAULT_LIMIT, MAX_ACTIVE, ALLOWED_CHAT_ID, ALLOWED_THREAD_ID,
//                       AUTO_APPROVE_GROUP, TOPIC_PLAIN_TEXT
// Database: D1 binding "DB" (see schema.sql)

export const TEMPLATES = ["clean-light", "clean-dark", "terrazzo", "editorial", "neon", "sunset", "mint", "bold", "slate", "photo"];
export const FRAMES = ["laptop", "tablet", "monitor", "card", "glass", "plain", "brutal"];
export const CAPTIONS = ["pill", "box", "text", "underline"];
export const THEMES = ["paper", "dark", "mint", "sunset"];
export const DEPTHS = [["Natural", 0], ["Warm", 1], ["Deep", 2], ["Very deep", 3]];
export const FORMATS = [["Vertical 9:16 (Reels, Stories, TikTok)", "vertical"], ["Instagram feed 3:4 (1080x1440)", "instagram"], ["Instagram feed 4:5 (1080x1350)", "instagram45"], ["Landscape 16:9", "landscape"]];
// VIDEO KINDS: add a new category here (and a runner in avx_job.py with @kind("<id>")). `pages` lists the settings pages that kind uses.
export const KINDS = [
  { id: "screen", label: "🖱 Real browser demo (mouse + keyboard)", short: "Browser demo", pages: ["tpl", "fmt", "cap", "frame"] },
  { id: "animation", label: "🎞 Animated explainer (motion graphics)", short: "Animated", pages: ["tpl"] },
];
export const LANGS = [["Auto-detect", "auto"], ["English", "English"], ["Bangla", "Bangla"], ["Hindi", "Hindi"]];
export const MUSICS = [["Auto (fits the video kind)", "auto"], ["No music", "none"], ["Lo-fi chill", "lofi"], ["Upbeat bright", "upbeat"], ["Tech pulse", "tech"], ["Ambient pads", "ambient"], ["Corporate piano", "corporate"], ["My own file (music/custom.mp3)", "custom"]];
export const MUSIC_LEVELS = [["Low (under the voice)", "low"], ["Medium", "medium"]];
export const EXTRAS = [["Send the script text", "script"], ["Send the transcript file", "transcript"]];
export const PRESETS = {
  "Fast tips": "fast, punchy tips reel for beginners, friendly, about 35 seconds",
  "Tutorial": "calm step-by-step tutorial, clear and patient, about 50 seconds",
  "Tool review": "honest first-impression review of a free tool: what it does, what is good, one limit, about 45 seconds",
  "News style": "short news-style explainer, neutral and factual tone, about 40 seconds",
};
export const DEFAULT_GENRES = [
  { key: "tech-news", label: "💻 Tech news", desc: "the most interesting technology news and launches this week" },
  { key: "github-repo", label: "🧰 New GitHub repos", desc: "brand-new open-source GitHub repositories that are taking off" },
  { key: "ai-model", label: "🤖 New AI models", desc: "newly released or trending AI models and AI tools" },
  { key: "cool-tool", label: "🌐 New websites & tools", desc: "new free websites and web tools worth showing" },
];
export const DEFAULTS = {
  kind: "screen", language: "auto", template: "clean-light", theme: "paper", depth: 1, gender: "male", outputs: ["vertical", "instagram"], captions: "auto",
  frame: "auto", music: "auto", music_level: "low", video_type: "", extras: [], genre: "",
};
const SLOT_SECONDS = 1800;
const BTN = { newVideo: "🎬 New video", settings: "⚙️ Settings", auto: "🔥 Auto topic" };

// ---------------------------------------------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------------------------------------------
export function looksLikeScript(t) {
  return /^\s*video\s*:/im.test(t) || t.includes("||") || /\[(goto|click|type|scroll|upload|verify|explore|hover|wait|waitfor|press)\b/i.test(t);
}
const adminIds = (env) => String(env.ADMIN_IDS || "").split(",").map((s) => s.trim()).filter(Boolean).map(Number);
const today = (now) => new Date(now * 1000).toISOString().slice(0, 10);
const esc = (s) => String(s ?? "").replace(/[<>&]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;" }[c]));
const b64e = (u8) => btoa(String.fromCharCode(...u8));
const b64d = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const chunk = (arr, n) => { const o = []; for (let i = 0; i < arr.length; i += n) o.push(arr.slice(i, i + n)); return o; };
const slug = (s) => String(s).toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 24) || "genre";
const kindOf = (id) => KINDS.find((k) => k.id === id) || KINDS[0];
const rad = (on, t) => `${on ? "🔘" : "⚪"} ${t}`;
const chk = (on, t) => `${on ? "✅" : "⬜"} ${t}`;

export async function encryptPayload(obj, keyB64) {
  const key = await crypto.subtle.importKey("raw", b64d(keyB64), "AES-GCM", false, ["encrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(JSON.stringify(obj))));
  const out = new Uint8Array(12 + ct.length);
  out.set(iv); out.set(ct, 12);
  return b64e(out);
}

export function staticKeyboard() {
  return { reply_markup: { keyboard: [[{ text: BTN.newVideo }, { text: BTN.settings }, { text: BTN.auto }]], resize_keyboard: true, is_persistent: true, input_field_placeholder: "Send an idea, or tap a button" } };
}

// ---------------------------------------------------------------------------------------------------------------
// storage: D1 in production, any object with the same methods in tests
// ---------------------------------------------------------------------------------------------------------------
const hydrate = (r) => r && { ...r, settings: { ...DEFAULTS, ...JSON.parse(r.settings || "{}") }, files: JSON.parse(r.files || "[]") };
export function d1Store(db) {
  return {
    async get(id) { return hydrate(await db.prepare("SELECT * FROM users WHERE id=?").bind(id).first()); },
    async put(u) {
      await db.prepare(`INSERT INTO users(id,name,role,status,settings,state,files,files_at,day,used,lim,active_until,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, role=excluded.role, status=excluded.status, settings=excluded.settings, state=excluded.state,
        files=excluded.files, files_at=excluded.files_at, day=excluded.day, used=excluded.used, lim=excluded.lim, active_until=excluded.active_until`)
        .bind(u.id, u.name, u.role, u.status, JSON.stringify(u.settings), u.state, JSON.stringify(u.files), u.files_at, u.day, u.used, u.lim, u.active_until, u.created).run();
    },
    async list() { return ((await db.prepare("SELECT * FROM users ORDER BY created").all()).results || []).map(hydrate); },
    async activeCount(now) { return (await db.prepare("SELECT COUNT(*) AS c FROM users WHERE active_until > ?").bind(now).first()).c; },
    async getConfig(key) { const r = await db.prepare("SELECT value FROM config WHERE key=?").bind(key).first(); return r ? r.value : null; },
    async setConfig(key, value) { await db.prepare("INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value").bind(key, value).run(); },
    async coveredList(genre, n) { return ((await db.prepare("SELECT title,url FROM covered WHERE genre=? ORDER BY id DESC LIMIT ?").bind(genre, n).all()).results || []); },
    async coveredAdd(genre, title, url) { await db.prepare("INSERT INTO covered(genre,title,url,ts) VALUES(?,?,?,?)").bind(genre, String(title).slice(0, 200), String(url).slice(0, 400), Math.floor(Date.now() / 1000)).run(); },
  };
}

// ---------------------------------------------------------------------------------------------------------------
// the bot
// ---------------------------------------------------------------------------------------------------------------
export function createBot({ env, store, tg, github, activeRuns = async () => null, commits = async () => [], now = () => Math.floor(Date.now() / 1000), rand = Math.random }) {
  const admins = adminIds(env);
  const defaultLimit = Number(env.DEFAULT_LIMIT || 3);
  const maxActive = Number(env.MAX_ACTIVE || 4);
  const allowedChat = env.ALLOWED_CHAT_ID ? Number(env.ALLOWED_CHAT_ID) : null;
  const allowedThread = env.ALLOWED_THREAD_ID ? Number(env.ALLOWED_THREAD_ID) : null;
  let curChat = null, curThread = null, curMsgId = null, curGroup = false;      // the message being handled (one bot object per request)

  const safe = async (method, params) => { try { return await tg(method, params); } catch (e) { return null; } };   // cosmetic calls must never break a request
  const say = (chat, text, extra = {}) => {
    const here = chat === curChat;
    const p = { chat_id: chat, text, parse_mode: "HTML", disable_web_page_preview: true, ...(curThread && here ? { message_thread_id: curThread } : {}), ...extra };
    const rm = p.reply_markup;
    if (curGroup && here && rm && (rm.keyboard || rm.remove_keyboard || rm.force_reply) && !extra.shared) {
      p.reply_markup = { ...rm, selective: true };
      p.reply_parameters = { message_id: curMsgId, allow_sending_without_reply: true };
    }
    delete p.shared;
    return tg("sendMessage", p);
  };
  const stateOf = (u) => { try { return JSON.parse(u.state || "{}") || {}; } catch { return {}; } };
  const setState = async (u, st) => { u.state = st ? JSON.stringify(st) : ""; await store.put(u); };

  async function isGroupMember(uid) {
    if (allowedChat === null || String(env.AUTO_APPROVE_GROUP || "1") === "0") return false;
    try {
      const r = await tg("getChatMember", { chat_id: allowedChat, user_id: uid });
      return ["creator", "administrator", "member"].includes(r.status) || (r.status === "restricted" && r.is_member === true);
    } catch { return false; }
  }

  async function ensureUser(from) {
    let u = await store.get(from.id);
    const isAdmin = admins.includes(from.id);
    const name = [from.first_name, from.last_name].filter(Boolean).join(" ") || from.username || String(from.id);
    const member = !isAdmin && (!u || u.status === "pending") && (await isGroupMember(from.id));
    if (u && u.status === "pending" && member) { u.status = "approved"; await store.put(u); u.autoApproved = true; }
    if (!u) {
      u = { id: from.id, name, role: isAdmin ? "admin" : "member", status: isAdmin || member ? "approved" : "pending", settings: { ...DEFAULTS }, state: "", files: [], files_at: 0, day: "", used: 0, lim: defaultLimit, active_until: 0, created: now() };
      await store.put(u);
      u.isNew = true;
      if (member) u.autoApproved = true;
    } else if (isAdmin && (u.role !== "admin" || u.status !== "approved")) {
      u.role = "admin"; u.status = "approved"; await store.put(u);
    }
    return u;
  }

  async function genres() {
    let custom = [];
    try { custom = JSON.parse((await store.getConfig("genres")) || "[]"); } catch { custom = []; }
    return [...DEFAULT_GENRES, ...custom];
  }
  const quotaLine = (u) => (u.role === "admin" ? "unlimited" : `${u.day === today(now()) ? u.used : 0}/${u.lim}`);

  // ----- the settings panel (inline keyboard, edited in place) ---------------------------------------------------
  const cb = (u, page, act) => `p|${u.id}|${page}|${act}`;
  const back = (u) => [{ text: "‹ Back", callback_data: cb(u, "home", "go") }];

  async function view(u, page) {
    const s = u.settings, k = kindOf(s.kind), isAnim = s.kind === "animation";
    const btn = (text, act, pg = page) => ({ text, callback_data: cb(u, pg, act) });
    const go = (text, to) => ({ text, callback_data: cb(u, to, "go") });
    if (page === "kind") {
      return { text: "<b>What kind of video?</b>\nMore categories will be added here later.", rows: [...KINDS.map((x) => [btn(rad(s.kind === x.id, x.label), "s:" + x.id)]), back(u)] };
    }
    if (page === "lang") return { text: "<b>Language of the narration</b>", rows: [...LANGS.map(([n, v]) => [btn(rad(s.language === v, n), "s:" + v)]), back(u)] };
    if (page === "tpl") {
      if (isAnim) return { text: "<b>Theme</b> of the animated explainer", rows: [...chunk(THEMES.map((t) => btn(rad(s.theme === t, t), "s:" + t)), 2), back(u)] };
      return { text: "<b>Template</b> (the look of the reel)", rows: [...chunk(TEMPLATES.map((t) => btn(rad(s.template === t, t), "s:" + t)), 2), [btn(rad(s.template === "random", "🎲 Surprise me"), "s:random")], back(u)] };
    }
    if (page === "voice") {
      return { text: "<b>Voice</b>: Male or Female, then how deep it sounds.", rows: [[btn(rad(s.gender === "male", "Male"), "g:male"), btn(rad(s.gender === "female", "Female"), "g:female")],
        ...chunk(DEPTHS.map(([n, v]) => btn(rad(Number(s.depth) === v, n), "d:" + v)), 2), back(u)] };
    }
    if (page === "fmt") return { text: "<b>Formats</b> to make (tap several)", rows: [...FORMATS.map(([n, v]) => [btn(chk(s.outputs.includes(v), n), "t:" + v)]), back(u)] };
    if (page === "cap") return { text: "<b>Subtitle style</b> (always one line)", rows: [...chunk([btn(rad(s.captions === "auto", "Auto"), "s:auto"), ...CAPTIONS.map((c) => btn(rad(s.captions === c, c), "s:" + c))], 2), back(u)] };
    if (page === "frame") return { text: "<b>Device frame</b> around the recording", rows: [...chunk([btn(rad(s.frame === "auto", "Auto"), "s:auto"), ...FRAMES.map((f) => btn(rad(s.frame === f, f), "s:" + f))], 2), back(u)] };
    if (page === "music") {
      return { text: "<b>Background music</b>: original tracks made by the bot (no copyright problems). It fades under the voice.\n<i>Tip: choose “No music” if you add a trending sound inside Instagram yourself.</i>",
        rows: [...MUSICS.map(([n, v]) => [btn(rad(s.music === v, n), "s:" + v)]), MUSIC_LEVELS.map(([n, v]) => btn(rad(s.music_level === v, "Volume: " + n), "l:" + v)), back(u)] };
    }
    if (page === "extras") return { text: "<b>Extras</b> sent with every video", rows: [...EXTRAS.map(([n, v]) => [btn(chk(s.extras.includes(v), n), "t:" + v)]), back(u)] };
    if (page === "type") {
      return { text: `<b>Video type</b>: the style every video follows until you change it.\nNow: <i>${esc(s.video_type || "none")}</i>`,
        rows: [...chunk(Object.keys(PRESETS).map((p) => btn(rad(s.video_type === PRESETS[p], p), "p:" + p)), 2), [btn("✍️ Describe it in my own words", "own"), btn("🗑 Clear", "clr")], back(u)] };
    }
    if (page === "topic") {
      const gs = await genres();
      const rows = [[btn(rad(!s.genre, "No topic (I send ideas myself)"), "s:")], ...gs.map((g) => [btn(rad(s.genre === g.key, g.label), "s:" + g.key)])];
      const tail = [];
      if (u.role === "admin") tail.push(btn("➕ Add a genre", "add"), btn("🗑 Remove", "rm", "genrerm"));
      const cur = gs.find((g) => g.key === s.genre);
      return { text: `<b>Topic</b>: pick one and press <b>🔥 Auto topic</b>. The AI researches fresh news/sites on that genre by itself and decides the rest.\n${cur ? `Now: <i>${esc(cur.desc)}</i>` : "Now: none"}`,
        rows: [...rows, ...(cur ? [[btn("🚀 Start with this topic", "start")]] : []), tail.length ? tail : [], back(u)].filter((r) => r.length) };
    }
    if (page === "genrerm") {
      const custom = (await genres()).filter((g) => g.custom);
      return { text: custom.length ? "<b>Remove a custom genre</b>" : "No custom genres yet.", rows: [...custom.map((g) => [btn("❌ " + g.label, "d:" + g.key)]), [go("‹ Back", "topic")]] };
    }
    if (page === "ver" && u.role === "admin") {
      const list = await commits().catch(() => []);
      const ref = (await store.getConfig("ref")) || "";
      return { text: `<b>Versions</b> (admin only)\nJobs run: <b>${ref ? "pinned " + esc(ref.slice(0, 7)) : "the latest version"}</b>\nTap a version to run jobs on it. Your code is untouched.`,
        rows: [...list.slice(0, 8).map((c) => [btn(`${ref === c.sha ? "📌" : "⏪"} ${c.sha.slice(0, 7)} · ${c.msg.slice(0, 26)}`, "s:" + c.sha)]), [btn("🔄 Always the latest", "latest")], [{ text: "✖ Close", callback_data: cb(u, "home", "x") }]] };
    }
    // home
    const gs = await genres();
    const g = gs.find((x) => x.key === s.genre);
    const dn = DEPTHS.find((d) => Number(d[1]) === Number(s.depth));
    const pages = k.pages;
    const b = (label, to) => ({ text: label + " ▸", callback_data: cb(u, to, "go") });
    const items = [b(`${k.label.split(" ")[0]} ${k.short}`, "kind"), b(`🌐 ${s.language === "auto" ? "Auto" : s.language}`, "lang")];
    if (pages.includes("tpl")) items.push(b(`🎨 ${isAnim ? s.theme : s.template}`, "tpl"));
    items.push(b(`🗣 ${s.gender === "male" ? "Male" : "Female"} · ${dn ? dn[0] : "Deep"}`, "voice"));
    if (pages.includes("fmt")) items.push(b(`📐 ${s.outputs.length} format${s.outputs.length === 1 ? "" : "s"}`, "fmt"));
    if (pages.includes("cap")) items.push(b(`💬 ${s.captions === "auto" ? "auto" : s.captions}`, "cap"));
    if (pages.includes("frame")) items.push(b(`🧩 ${s.frame === "auto" ? "auto" : s.frame}`, "frame"));
    items.push(b(`🎵 ${s.music}`, "music"), b(`🔥 ${g ? g.label.replace(/^\S+\s/, "") : "no topic"}`, "topic"), b(`✍️ ${s.video_type ? "set" : "none"}`, "type"), b("📦 Extras", "extras"));
    const rows = chunk(items, 2);
    if (u.role === "admin") rows.push([{ text: "🧩 Versions ▸", callback_data: cb(u, "ver", "go") }]);
    rows.push([{ text: g ? "🚀 Start auto-topic video" : "🚀 Pick a topic to auto-start", callback_data: cb(u, "home", g ? "start" : "topicgo") }, { text: "✖ Close", callback_data: cb(u, "home", "x") }]);
    return { text: `⚙️ <b>Settings</b>  ·  videos today: ${quotaLine(u)}\n${esc(k.label)}${s.video_type ? `\n✍️ <i>${esc(s.video_type.slice(0, 90))}</i>` : ""}`, rows };
  }

  async function showPanel(u, chat, messageId, page = "home") {
    const v = await view(u, page);
    const params = { text: v.text, parse_mode: "HTML", reply_markup: { inline_keyboard: v.rows } };
    if (messageId) { await safe("editMessageText", { chat_id: chat, message_id: messageId, ...params }); return messageId; }
    const st = stateOf(u);
    if (st.pm && st.pc === chat) await safe("deleteMessage", { chat_id: chat, message_id: st.pm });     // never two panels
    const sent = await say(chat, v.text, { reply_markup: { inline_keyboard: v.rows } });
    await setState(u, { ...st, pm: sent && sent.message_id, pc: chat });
    return sent && sent.message_id;
  }

  async function applyAction(u, page, act, ctx) {
    const s = u.settings;
    const [op, ...rest] = act.split(":");
    const val = rest.join(":");
    if (op === "go") return { page: val || page };
    if (op === "x") { await safe("deleteMessage", { chat_id: ctx.chat, message_id: ctx.mid }); await setState(u, { ...stateOf(u), pm: 0 }); return { closed: true }; }
    if (op === "topicgo") return { page: "topic" };
    if (op === "start") {
      const err = await startJob(u, ctx.chat, ctx.thread, "", [], true);
      if (err) return { toast: err, alert: true };
      await safe("deleteMessage", { chat_id: ctx.chat, message_id: ctx.mid });
      await setState(u, { ...stateOf(u), pm: 0 });
      return { closed: true, toast: "Started" };
    }
    if (page === "kind" && op === "s" && KINDS.some((x) => x.id === val)) { s.kind = val; }
    else if (page === "lang" && op === "s") s.language = val;
    else if (page === "tpl" && op === "s") { if (s.kind === "animation") s.theme = val; else s.template = val; }
    else if (page === "voice" && op === "g") s.gender = val;
    else if (page === "voice" && op === "d") s.depth = Number(val);
    else if (page === "fmt" && op === "t") { s.outputs = s.outputs.includes(val) ? s.outputs.filter((x) => x !== val) : [...s.outputs, val]; if (!s.outputs.length) s.outputs = ["vertical"]; }
    else if (page === "cap" && op === "s") s.captions = val;
    else if (page === "frame" && op === "s") s.frame = val;
    else if (page === "music" && op === "s") s.music = val;
    else if (page === "music" && op === "l") s.music_level = val;
    else if (page === "extras" && op === "t") s.extras = s.extras.includes(val) ? s.extras.filter((x) => x !== val) : [...s.extras, val];
    else if (page === "type" && op === "p") s.video_type = PRESETS[val] || s.video_type;
    else if (page === "type" && op === "clr") s.video_type = "";
    else if (page === "type" && op === "own") { await setState(u, { ...stateOf(u), w: "type", c: ctx.chat, pm: ctx.mid }); return { page: "type", note: "Send your description as a message (or /cancel)." }; }
    else if (page === "topic" && op === "s") s.genre = val;
    else if (page === "topic" && op === "add" && u.role === "admin") { await setState(u, { ...stateOf(u), w: "genre", c: ctx.chat, pm: ctx.mid }); return { page: "topic", note: "Send: name: what to research (for example  web-theme: free website theme prompts websites)" }; }
    else if (page === "genrerm" && op === "d" && u.role === "admin") {
      const custom = (await genres()).filter((g) => g.custom && g.key !== val);
      await store.setConfig("genres", JSON.stringify(custom));
      if (s.genre === val) s.genre = "";
    } else if (page === "ver" && u.role === "admin" && op === "s") { await store.setConfig("ref", val); }
    else if (page === "ver" && u.role === "admin" && op === "latest") { await store.setConfig("ref", ""); }
    else return {};
    await store.put(u);
    return { toast: "✓ Saved" };
  }

  async function onCallback(c) {
    const answer = (text, alert = false) => safe("answerCallbackQuery", { callback_query_id: c.id, ...(text ? { text, show_alert: alert } : {}) });
    if (/^(ap|bl):\d+$/.test(String(c.data || ""))) return adminDecision(c);
    const parts = String(c.data || "").split("|");
    if (parts[0] !== "p" || parts.length < 4 || !c.message) return answer();
    const owner = Number(parts[1]), page = parts[2], act = parts.slice(3).join("|");
    if (owner !== c.from.id) return answer("This panel belongs to someone else. Send /settings for your own.", true);
    const u = await store.get(owner);
    if (!u || u.status !== "approved") return answer("Not approved yet.");
    const ctx = { chat: c.message.chat.id, mid: c.message.message_id, thread: c.message.message_thread_id };
    curChat = ctx.chat; curThread = ctx.thread || null; curGroup = c.message.chat.type !== "private";
    const r = await applyAction(u, page, act, ctx);
    if (r.closed) return answer(r.toast);
    const nextPage = r.page || (act.startsWith("go") ? act.split(":")[1] : page);
    const v = await view(u, nextPage);
    await safe("editMessageText", { chat_id: ctx.chat, message_id: ctx.mid, text: v.text + (r.note ? `\n\n👉 ${esc(r.note)}` : ""), parse_mode: "HTML", reply_markup: { inline_keyboard: v.rows } });
    return answer(r.toast, !!r.alert);
  }

  async function adminDecision(c) {
    await safe("answerCallbackQuery", { callback_query_id: c.id });
    if (!admins.includes(c.from.id)) return;
    const id = Number(String(c.data).split(":")[1]);
    const m = await store.get(id);
    if (!m) return;
    const approve = String(c.data).startsWith("ap");
    m.status = approve ? "approved" : "blocked"; await store.put(m);
    if (approve) await safe("sendMessage", { chat_id: m.id, text: "✅ You are approved! Send /start to begin." });
    await safe("editMessageText", { chat_id: c.message.chat.id, message_id: c.message.message_id, text: `${approve ? "✅ Approved" : "⛔ Blocked"}: ${m.name} (${m.id})` });
  }

  // ----- starting a video ----------------------------------------------------------------------------------------
  async function releaseStale(u, t) {
    const n = await activeRuns().catch(() => null);
    if (n !== 0) return 0;
    let freed = 0;
    for (const m of await store.list()) {
      if (m.active_until > t && t - (m.active_until - SLOT_SECONDS) > 90) {
        if (m.id === u.id) u.active_until = 0;
        m.active_until = 0; await store.put(m); freed++;
      }
    }
    return freed;
  }

  /** returns an error text (shown as a toast or one message) or null when the video was started */
  async function startJob(u, chat, thread, text, files, auto = false) {
    const t = now();
    if (u.active_until > t || (await store.activeCount(t)) >= maxActive) await releaseStale(u, t);
    if (u.role !== "admin") {
      if (u.day !== today(t)) { u.day = today(t); u.used = 0; }
      if (u.used >= u.lim) { await store.put(u); return `You used your ${u.lim} videos for today (resets 00:00 UTC).`; }
    }
    if (u.active_until > t) return "A video is already being made for you. Wait for it to arrive.";
    if ((await store.activeCount(t)) >= maxActive) return "All machines are busy. Try again in a few minutes.";
    const s = u.settings;
    const gs = await genres();
    const genre = gs.find((g) => g.key === s.genre);
    if (auto && !genre) return "Pick a topic first (Settings > Topic).";
    const script = !auto && looksLikeScript(text);
    const anim = s.kind === "animation";
    const status = await safe("sendMessage", { chat_id: chat, text: "⏳ Starting …", ...(thread ? { message_thread_id: thread } : {}) });
    const payload = {
      id: `v${t}-${u.id}`, chat_id: chat, thread_id: thread || null, uid: u.id, user: u.name, status_message_id: status && status.message_id,
      mode: auto ? "auto" : (script && !anim ? "script" : "idea"), text: text.slice(0, 4000),
      files: (files || []).slice(0, 5).map((id, i) => ({ file_id: id, name: `photo${i + 1}.jpg` })),
      options: {
        kind: s.kind, template: s.template === "random" ? TEMPLATES[Math.floor(rand() * TEMPLATES.length)] : s.template, theme: s.theme,
        depth: Number(s.depth), gender: s.gender, outputs: anim ? ["vertical"] : (s.outputs.length ? s.outputs : ["vertical"]),
        captions: s.captions === "auto" ? undefined : s.captions, frame: s.frame === "auto" ? undefined : s.frame,
        video_type: s.video_type || undefined, music: s.music, music_level: s.music_level, extras: s.extras,
        language: s.language !== "auto" ? s.language : (/[\u0980-\u09FF]/.test(text) ? "Bangla" : /[\u0900-\u097F]/.test(text) ? "Hindi" : "English"),
        seconds: anim ? 60 : 40,
      },
    };
    if (auto) {
      payload.genre = { key: genre.key, label: genre.label, desc: genre.desc, custom: !!genre.custom };
      payload.avoid = (await store.coveredList(genre.key, 25).catch(() => [])) || [];
    }
    payload.ref = (await store.getConfig("ref").catch(() => "")) || "";
    try {
      await github(payload);
    } catch (e) {
      if (status) await safe("editMessageText", { chat_id: chat, message_id: status.message_id, text: "❌ I could not start the machine: " + String(e.message || e).slice(0, 160) });
      return "Could not start: " + String(e.message || e).slice(0, 120);
    }
    u.used += 1; u.day = today(t); u.active_until = t + SLOT_SECONDS; u.files = []; await store.put(u);
    return null;
  }

  // ----- admin ---------------------------------------------------------------------------------------------------
  async function notifyAdmins(u, auto = false) {
    for (const a of admins) {
      await safe("sendMessage", { chat_id: a, text: auto ? `✅ <b>${esc(u.name)}</b> (id <code>${u.id}</code>) is in the agency group and was approved automatically.` : `🙋 New member wants access:\n<b>${esc(u.name)}</b>  (id <code>${u.id}</code>)`, parse_mode: "HTML",
        reply_markup: { inline_keyboard: [auto ? [{ text: "⛔ Block", callback_data: `bl:${u.id}` }] : [{ text: "✅ Approve", callback_data: `ap:${u.id}` }, { text: "⛔ Block", callback_data: `bl:${u.id}` }]] } });
    }
  }
  async function setStatus(id, status) { const u = await store.get(id); if (!u) return null; u.status = status; await store.put(u); return u; }

  async function adminCommand(u, chat, cmd, arg) {
    const id = Number((arg || "").split(/\s+/)[0]);
    if (cmd === "/approve" || cmd === "/block") {
      if (!id) return say(chat, `Usage: <code>${cmd} 123456789</code>`);
      const m = await setStatus(id, cmd === "/approve" ? "approved" : "blocked");
      if (!m) return say(chat, "I don't know that id yet (the person must message the bot once).");
      if (cmd === "/approve") await safe("sendMessage", { chat_id: m.id, text: "✅ You are approved! Send /start to begin." });
      return say(chat, `${cmd === "/approve" ? "Approved" : "Blocked"} ${esc(m.name)} (${m.id}).`);
    }
    if (cmd === "/limit") {
      const n = Number((arg || "").split(/\s+/)[1]);
      const m = id && (await store.get(id));
      if (!m || !(n >= 0)) return say(chat, "Usage: <code>/limit 123456789 5</code>");
      m.lim = n; await store.put(m); return say(chat, `${esc(m.name)} can now make ${n} videos per day.`);
    }
    if (cmd === "/members") {
      const all = await store.list();
      return say(chat, all.map((m) => `${m.status === "approved" ? "✅" : m.status === "blocked" ? "⛔" : "⏳"} ${esc(m.name)} <code>${m.id}</code> ${m.role}${m.role === "admin" ? "" : ` ${m.day === today(now()) ? m.used : 0}/${m.lim}`}`).join("\n") || "No members yet.");
    }
    if (cmd === "/reset") {
      if ((arg || "").trim().toLowerCase() === "all") {
        let n = 0;
        for (const m of await store.list()) if (m.active_until > 0) { m.active_until = 0; await store.put(m); n++; }
        return say(chat, `Freed ${n} slot(s).`);
      }
      const target = id ? await store.get(id) : u;
      if (!target) return say(chat, "I don't know that id.");
      target.active_until = 0; await store.put(target);
      return say(chat, `Freed the slot of ${esc(target.name)}.`);
    }
    if (cmd === "/stats") {
      const all = await store.list(); const t = now();
      return say(chat, `Members: ${all.length}\nApproved: ${all.filter((m) => m.status === "approved").length}\nBuilding now: ${await store.activeCount(t)}\nVideos started today: ${all.filter((m) => m.day === today(t)).reduce((a, m) => a + m.used, 0)}`);
    }
    if (cmd === "/versions") return showPanel(u, chat, 0, "ver");
    if (cmd === "/rollback" || cmd === "/latest") {
      if (cmd === "/latest") { await store.setConfig("ref", ""); return say(chat, "🔄 Jobs run the <b>latest</b> version again."); }
      const list = await commits().catch(() => []);
      if (list.length < 2) return say(chat, "I could not read the version list from GitHub.");
      const cur = (await store.getConfig("ref")) || "";
      const idx = cur ? list.findIndex((c) => c.sha === cur) : 0;
      const target = list[Math.min(list.length - 1, idx + 1)];
      await store.setConfig("ref", target.sha);
      return say(chat, `⏪ Rolled back: jobs now run version <b>${target.sha.slice(0, 7)}</b> (${esc(target.msg.slice(0, 50))}).\n/rollback goes one step further back, /latest returns to the newest. The Worker itself: <code>wrangler rollback</code>.`);
    }
  }

  const HELP = "<b>How it works</b>\n⚙️ <b>Settings</b> opens one panel (kind of video, language, look, voice, music, topics, video type).\n🎬 <b>New video</b>: send an idea or a script.\n🔥 <b>Auto topic</b>: the AI researches something new in your chosen genre and makes the video.\nCommands: /settings /video &lt;idea&gt; /auto /cancel";

  // ----- messages ------------------------------------------------------------------------------------------------
  async function onMessage(msg) {
    if (!msg.from || msg.from.is_bot) return;
    const chat = msg.chat.id, thread = msg.message_thread_id;
    const isPrivate = msg.chat.type === "private";
    if (!isPrivate && allowedChat !== null) {
      if (chat !== allowedChat) return;
      if (allowedThread !== null && Number(thread || 0) !== allowedThread) return;
    }
    curChat = chat; curThread = thread || null; curMsgId = msg.message_id; curGroup = !isPrivate;
    const u = await ensureUser(msg.from);
    if (u.autoApproved) await notifyAdmins(u, true);
    if (u.status === "blocked") return;
    if (u.status === "pending") {
      if (isPrivate) await say(chat, "Hi! You're on the waiting list. The admin has to approve you first - I'll message you here when it happens.");
      if (u.isNew) await notifyAdmins(u);
      return;
    }
    const text = (msg.text || msg.caption || "").trim();
    const del = () => safe("deleteMessage", { chat_id: chat, message_id: msg.message_id });
    const fileId = msg.photo ? msg.photo[msg.photo.length - 1].file_id : (msg.document && /^image\//.test(msg.document.mime_type || "") ? msg.document.file_id : null);
    if (fileId) {
      if (now() - u.files_at > 900) u.files = [];
      u.files = [...u.files, fileId].slice(-5); u.files_at = now(); await store.put(u);
      if (!text) { await safe("setMessageReaction", { chat_id: chat, message_id: msg.message_id, reaction: [{ type: "emoji", emoji: "👍" }] }); return; }   // a reaction instead of a reply
    }
    if (!text) return;
    const st = stateOf(u);
    const cmdm = text.match(/^\/(\w+)(?:@\w+)?\s*([\s\S]*)$/);
    if (cmdm) {
      const cmd = "/" + cmdm[1].toLowerCase(), arg = cmdm[2].trim();
      if (["/approve", "/block", "/limit", "/members", "/stats", "/reset", "/versions", "/rollback", "/latest"].includes(cmd)) { if (u.role === "admin") { await adminCommand(u, chat, cmd, arg); await del(); } return; }
      if (cmd === "/panel") {
        if (u.role !== "admin" || isPrivate) return;
        await del();
        return say(chat, "🎬 <b>Video bot</b>. Use the buttons below, or <code>/video your idea</code>.", { ...staticKeyboard(), shared: true });
      }
      if (cmd === "/start" || cmd === "/menu") { return say(chat, `Welcome ${esc(u.name)}! 👋 Tap <b>⚙️ Settings</b> to choose what to make, then <b>🎬 New video</b>.`, staticKeyboard()); }
      if (cmd === "/settings" || cmd === "/status") { await showPanel(u, chat, 0, "home"); await del(); return; }
      if (cmd === "/help") return say(chat, HELP);
      if (cmd === "/cancel") { if (st.pr) await safe("deleteMessage", { chat_id: chat, message_id: st.pr }); await setState(u, { ...st, w: "", pr: 0 }); await del(); return; }
      if (cmd === "/video" || cmd === "/auto") {
        const err = cmd === "/auto" ? await startJob(u, chat, thread, "", [], true) : (arg ? await startJob(u, chat, thread, arg, u.files) : "Usage: /video your idea or script");
        if (err) await say(chat, "⚠️ " + esc(err));
        return;
      }
      return;
    }
    // text typed after "describe it", "add a genre", or "New video"
    if (st.w && st.c === chat) {
      if (st.w === "type") {
        u.settings.video_type = /^(clear|none|reset)$/i.test(text) ? "" : text.slice(0, 400);
        await setState(u, { ...st, w: "" }); await del();
        if (st.pm) await showPanel(u, chat, st.pm, "type");
        return;
      }
      if (st.w === "genre" && u.role === "admin") {
        const m = text.match(/^\s*([^:]{2,30}):\s*([\s\S]{4,160})$/);
        if (m) {
          const gs = (await genres()).filter((g) => g.custom);
          const key = slug(m[1]);
          const g = { key, label: "🏷 " + m[1].trim(), desc: m[2].trim(), custom: true };
          await store.setConfig("genres", JSON.stringify([...gs.filter((x) => x.key !== key), g]));
          u.settings.genre = key; await store.put(u);
          await setState(u, { ...st, w: "" }); await del();
          if (st.pm) await showPanel(u, chat, st.pm, "topic");
        }
        return;
      }
      if (st.w === "idea") {
        await setState(u, { ...st, w: "" });
        if (st.pr) await safe("deleteMessage", { chat_id: chat, message_id: st.pr });
        const err = await startJob(u, chat, thread, text, u.files);
        if (err) await say(chat, "⚠️ " + esc(err));
        return;
      }
    }
    // the three static buttons
    if (text === BTN.settings) { await showPanel(u, chat, 0, "home"); await del(); return; }
    if (text === BTN.newVideo) {
      await del();
      const sent = await say(chat, "🎬 Send your idea (or a full script). You can attach photos first.", { reply_markup: { force_reply: true, input_field_placeholder: "Describe the video…" } });
      await setState(u, { ...st, w: "idea", c: chat, pr: sent && sent.message_id });
      return;
    }
    if (text === BTN.auto) {
      await del();
      if (!u.settings.genre) { await showPanel(u, chat, 0, "topic"); return; }
      const err = await startJob(u, chat, thread, "", [], true);
      if (err) await say(chat, "⚠️ " + esc(err));
      return;
    }
    // plain text: private chat = an idea/script; group = only if enabled or in reply to the bot
    if (!isPrivate) {
      const replyToBot = msg.reply_to_message && msg.reply_to_message.from && msg.reply_to_message.from.is_bot;
      if (!(String(env.TOPIC_PLAIN_TEXT || "0") === "1" || replyToBot) || text.length < 6) return;
    }
    if (text.length < 6) return;
    const err = await startJob(u, chat, thread, text, u.files);
    if (err) await say(chat, "⚠️ " + esc(err));
  }

  return {
    async handle(update) {
      if (update.message) return onMessage(update.message);
      if (update.callback_query) return onCallback(update.callback_query);
    },
    async done(uid, refund = false) {
      const u = await store.get(Number(uid));
      if (!u) return;
      u.active_until = 0;
      if (refund && u.used > 0 && u.day === today(now())) u.used -= 1;            // no video delivered: it does not count against the daily limit
      await store.put(u);
    },
    async covered(genre, title, url) { if (genre && title && url) await store.coveredAdd(String(genre).slice(0, 40), title, url); },
  };
}

// ---------------------------------------------------------------------------------------------------------------
// Cloudflare entry
// ---------------------------------------------------------------------------------------------------------------
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const tg = async (method, params) => {
      const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(params) });
      const d = await r.json();
      if (!d.ok) throw new Error(`Telegram ${method}: ${d.description}`);
      return d.result;
    };
    const gh = (path) => fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/${path}`, {
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "videobot-worker" } });
    const github = async (payload) => {
      const enc = await encryptPayload(payload, env.PAYLOAD_KEY);
      const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${env.WORKFLOW_FILE || "make-video.yml"}/dispatches`, {
        method: "POST",
        headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "videobot-worker", "content-type": "application/json" },
        body: JSON.stringify({ ref: env.GITHUB_REF || "main", inputs: { payload: enc, ref: payload.ref || "" } }),
      });
      if (r.status !== 204) throw new Error(`GitHub answered ${r.status}`);
    };
    const activeRuns = async () => {
      const r = await gh(`actions/workflows/${env.WORKFLOW_FILE || "make-video.yml"}/runs?per_page=20`);
      if (!r.ok) return null;
      const d = await r.json();
      return (d.workflow_runs || []).filter((x) => ["queued", "in_progress", "waiting", "requested", "pending"].includes(x.status)).length;
    };
    const commits = async () => {
      const r = await gh(`commits?sha=${env.GITHUB_REF || "main"}&per_page=10`);
      if (!r.ok) return [];
      return (await r.json()).map((c) => ({ sha: c.sha, msg: String((c.commit && c.commit.message) || "").split("\n")[0], date: c.commit && c.commit.author && c.commit.author.date }));
    };
    const bot = createBot({ env, store: d1Store(env.DB), tg, github, activeRuns, commits });

    if (url.pathname === "/telegram" && request.method === "POST") {
      if (request.headers.get("x-telegram-bot-api-secret-token") !== env.WEBHOOK_SECRET) return new Response("forbidden", { status: 403 });
      const update = await request.json();
      ctx.waitUntil(bot.handle(update).catch((e) => console.log("handler error", String(e).slice(0, 200))));
      return new Response("ok");
    }
    const authed = request.headers.get("x-done-secret") === env.DONE_SECRET && !!env.DONE_SECRET;
    if (url.pathname === "/done" && request.method === "POST") {
      if (!authed) return new Response("forbidden", { status: 403 });
      const { uid, refund } = await request.json();
      await bot.done(uid, !!refund);
      return new Response("ok");
    }
    if (url.pathname === "/covered" && request.method === "POST") {
      if (!authed) return new Response("forbidden", { status: 403 });
      const { genre, title, url: u } = await request.json();
      await bot.covered(genre, title, u);
      return new Response("ok");
    }
    if (url.pathname === "/accounts") {
      if (!authed) return new Response("forbidden", { status: 403 });
      if (request.method === "GET") {
        const row = await env.DB.prepare("SELECT blob FROM accounts WHERE domain=?").bind(url.searchParams.get("domain") || "").first();
        return Response.json({ blob: row ? row.blob : null });
      }
      if (request.method === "POST") {
        const { domain, blob } = await request.json();
        if (!domain || !blob || String(blob).length > 4000) return new Response("bad request", { status: 400 });
        await env.DB.prepare("INSERT INTO accounts(domain, blob, created) VALUES(?,?,?) ON CONFLICT(domain) DO UPDATE SET blob=excluded.blob").bind(String(domain).slice(0, 120), String(blob), Math.floor(Date.now() / 1000)).run();
        return Response.json({ ok: true });
      }
    }
    if (url.pathname === "/setup" && url.searchParams.get("key") === env.SETUP_KEY && env.SETUP_KEY) {
      await tg("setWebhook", { url: `${url.origin}/telegram`, secret_token: env.WEBHOOK_SECRET, allowed_updates: ["message", "callback_query"], drop_pending_updates: true });
      await tg("setMyCommands", { commands: [{ command: "settings", description: "Open the settings panel" }, { command: "video", description: "Make a video from an idea or script" }, { command: "auto", description: "Auto-topic video from your chosen genre" }, { command: "help", description: "How it works" }] });
      return new Response("webhook and commands set");
    }
    return new Response("videobot is running");
  },
};
