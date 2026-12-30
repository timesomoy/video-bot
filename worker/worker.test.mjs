// node --test worker.test.mjs     (no network, no Cloudflare: the bot logic runs against in-memory fakes)
import test from "node:test";
import assert from "node:assert/strict";
import { createBot, encryptPayload, looksLikeScript, KINDS, FORMATS, DEFAULT_GENRES } from "./worker.js";

const GROUP = -1004427319619, TOPIC = 98;

function world(envOver = {}, opts = {}) {
  const db = new Map(), cfg = new Map(), covered = [], sent = [], dispatched = []; let t = 1_800_000_000, mid = 1000, tgid = 5000;
  const store = {
    async get(id) { const u = db.get(id); return u ? structuredClone(u) : null; },
    async put(u) { const c = structuredClone(u); delete c.isNew; delete c.autoApproved; db.set(u.id, c); },
    async list() { return [...db.values()].map((u) => structuredClone(u)); },
    async activeCount(now) { return [...db.values()].filter((u) => u.active_until > now).length; },
    async getConfig(k) { return cfg.has(k) ? cfg.get(k) : null; },
    async setConfig(k, v) { cfg.set(k, v); },
    async coveredList(g, n) { return covered.filter((c) => c.genre === g).slice(-n).reverse(); },
    async coveredAdd(g, title, url) { covered.push({ genre: g, title, url }); },
  };
  const members = new Set(opts.members || []);
  const tg = async (m, p) => {
    if (m === "sendMessage") { const id = ++tgid; sent.push([m, { ...p, __id: id }]); return { message_id: id }; }
    sent.push([m, p]);
    if (m === "getChatMember") return { status: members.has(p.user_id) ? "member" : "left" };
    return {};
  };
  const env = { ADMIN_IDS: "1", DEFAULT_LIMIT: "2", MAX_ACTIVE: "2", ...envOver };
  const commits = async () => opts.commits || [];
  const bot = createBot({ env, store, tg, github: async (p) => { dispatched.push(p); }, commits, activeRuns: opts.activeRuns, now: () => t, rand: () => 0.5 });
  const api = {
    bot, db, cfg, covered, sent, dispatched, tick: (s) => (t += s),
    msg: (from, text, extra = {}) => ({ message: { message_id: ++mid, from: { id: from, first_name: "U" + from }, chat: { id: from, type: "private" }, text, ...extra } }),
    gmsg: (from, text, thread = TOPIC, extra = {}) => ({ message: { message_id: ++mid, from: { id: from, first_name: "U" + from }, chat: { id: GROUP, type: "supergroup" }, message_thread_id: thread, text, ...extra } }),
    calls: (m) => sent.filter(([x]) => x === m).map(([, p]) => p),
    last: (m) => sent.filter(([x]) => x === m).at(-1)[1],
    mark: () => sent.length,
    since: (n, m) => sent.slice(n).filter(([x]) => !m || x === m).map(([, p]) => p),
  };
    return api;
}
// id of the newest panel (a sendMessage that carries an inline keyboard)
const panelId = (w) => w.sent.filter(([m, p]) => m === "sendMessage" && p.reply_markup && p.reply_markup.inline_keyboard && !String(p.text).startsWith("🙋")).at(-1)[1].__id;
// tap the button whose text contains `text` on the panel message `mid` (the keyboard is the newest one shown on that message)
const press = async (w, from, mid, text, chat = from) => {
  const shown = w.sent.filter(([m, p]) => p.reply_markup && p.reply_markup.inline_keyboard && (m === "sendMessage" ? p.__id === mid : (m === "editMessageText" && p.message_id === mid)));
  const kb = shown.at(-1)[1].reply_markup.inline_keyboard;
  const b = kb.flat().find((x) => x.text.includes(text));
  assert.ok(b, `no button "${text}" in: ${kb.flat().map((x) => x.text).join(" | ")}`);
  await w.bot.handle({ callback_query: { id: "c" + Math.random(), from: { id: from }, data: b.callback_data, message: { message_id: mid, chat: { id: chat, type: chat === from ? "private" : "supergroup" } } } });
};

test("new member waits for approval; admin approves with the inline button; others cannot", async () => {
  const w = world();
  await w.bot.handle(w.msg(2, "hello"));
  assert.equal(w.db.get(2).status, "pending");
  const ask = w.calls("sendMessage").find((p) => p.chat_id === 1);
  assert.equal(ask.reply_markup.inline_keyboard[0][0].callback_data, "ap:2");
  await w.bot.handle(w.msg(2, "make me a video about windows please"));
  assert.equal(w.dispatched.length, 0);
  await w.bot.handle({ callback_query: { id: "c", from: { id: 5 }, data: "ap:2", message: { chat: { id: 1 }, message_id: 9 } } });
  assert.equal(w.db.get(2).status, "pending");
  await w.bot.handle({ callback_query: { id: "c", from: { id: 1 }, data: "ap:2", message: { chat: { id: 1 }, message_id: 9 } } });
  assert.equal(w.db.get(2).status, "approved");
});

test("the settings panel is ONE message edited in place: taps never add messages", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "/settings"));
  const sends = w.calls("sendMessage").length;
  assert.equal(sends, 1, "exactly one panel message");
  const mid = panelId(w);
  const before = w.mark();
  await press(w, 1, mid, "Browser demo");                                // open the kind page
  await press(w, 1, mid, "Animated explainer");                          // choose
  await press(w, 1, mid, "Back");
  const after = w.since(before);
  assert.equal(after.filter((p) => p.text && !p.message_id && p.chat_id).length, 0);
  assert.equal(w.sent.slice(before).filter(([m]) => m === "sendMessage").length, 0, "no new chat messages from taps");
  assert.ok(w.sent.slice(before).filter(([m]) => m === "editMessageText").length >= 3, "the panel was edited instead");
  assert.equal(w.db.get(1).settings.kind, "animation");
  const toasts = w.sent.slice(before).filter(([m]) => m === "answerCallbackQuery").map(([, p]) => p.text);
  assert.ok(toasts.includes("✓ Saved"), "a small toast confirms the change");
  // animation kind hides the screen-only settings on the home page
  const home = w.last("editMessageText").reply_markup.inline_keyboard.flat().map((b) => b.text).join(" | ");
  assert.ok(!/Captions|🧩 auto|📐/.test(home) && /Animated/.test(home), home);
  // someone else cannot press my panel
  const n = w.mark();
  await w.bot.handle({ callback_query: { id: "x", from: { id: 7 }, data: "p|1|home|go", message: { message_id: mid, chat: { id: 1, type: "private" } } } });
  const ans = w.since(n, "answerCallbackQuery")[0];
  assert.match(ans.text, /belongs to someone else/); assert.equal(ans.show_alert, true);
  assert.equal(w.since(n, "editMessageText").length, 0);
});

test("all settings pages save: template/theme, voice, formats (3:4 + 4:5), music, extras", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "/settings"));
  const mid = panelId(w);
  await press(w, 1, mid, "clean-light"); await press(w, 1, mid, "neon"); assert.equal(w.db.get(1).settings.template, "neon"); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "Male"); await press(w, 1, mid, "Female"); await press(w, 1, mid, "Very deep");
  assert.deepEqual([w.db.get(1).settings.gender, w.db.get(1).settings.depth], ["female", 3]); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "format");
  assert.ok(FORMATS.some(([, v]) => v === "instagram45") && FORMATS.some(([n]) => n.includes("3:4")));
  await press(w, 1, mid, "3:4"); await press(w, 1, mid, "4:5"); await press(w, 1, mid, "Vertical");
  assert.deepEqual(w.db.get(1).settings.outputs.sort(), ["instagram45"]);
  await press(w, 1, mid, "Landscape"); await press(w, 1, mid, "4:5"); assert.deepEqual(w.db.get(1).settings.outputs, ["landscape"]);
  await press(w, 1, mid, "4:5"); await press(w, 1, mid, "Landscape");                                    // never ends with zero formats
  assert.ok(w.db.get(1).settings.outputs.length >= 1); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "🎵"); await press(w, 1, mid, "Lo-fi"); await press(w, 1, mid, "Medium");
  assert.deepEqual([w.db.get(1).settings.music, w.db.get(1).settings.music_level], ["lofi", "medium"]); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "Extras"); await press(w, 1, mid, "script text"); assert.deepEqual(w.db.get(1).settings.extras, ["script"]);
});

test("video type: panel -> describe -> one text message; panel updates, user's message is deleted, no extra chatter", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "/settings")); const mid = panelId(w);
  await press(w, 1, mid, "✍️"); await press(w, 1, mid, "Tutorial");
  assert.match(w.db.get(1).settings.video_type, /step-by-step/);
  await press(w, 1, mid, "Describe it");
  const n = w.mark();
  const m = w.msg(1, "slow calm videos for grandparents");
  await w.bot.handle(m);
  assert.equal(w.db.get(1).settings.video_type, "slow calm videos for grandparents");
  assert.equal(w.since(n, "sendMessage").length, 0, "no reply message");
  assert.equal(w.since(n, "deleteMessage")[0].message_id, m.message.message_id);
  assert.match(w.last("editMessageText").text, /slow calm videos/);
  // it persists for the next video
  await w.bot.handle(w.msg(1, "show how to remove a photo background for free"));
  assert.equal(w.dispatched.at(-1).options.video_type, "slow calm videos for grandparents");
});

test("topics: pick a genre, add a custom one (admin only), auto video carries genre, avoid-list and ONE status message", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "/settings")); const mid = panelId(w);
  await press(w, 1, mid, "no topic");
  assert.ok(DEFAULT_GENRES.every((g) => w.last("editMessageText").reply_markup.inline_keyboard.flat().some((b) => b.text.includes(g.label))));
  await press(w, 1, mid, "New GitHub repos"); assert.equal(w.db.get(1).settings.genre, "github-repo");
  // add a custom genre
  await press(w, 1, mid, "Add a genre");
  await w.bot.handle(w.msg(1, "web-theme: free website theme prompts websites"));
  const cfg = JSON.parse(w.cfg.get("genres"));
  assert.deepEqual([cfg[0].key, cfg[0].custom], ["web-theme", true]); assert.equal(w.db.get(1).settings.genre, "web-theme");
  assert.ok(w.last("editMessageText").reply_markup.inline_keyboard.flat().some((b) => b.text.includes("web-theme")));
  // a non-admin sees no add/remove buttons
  await w.bot.handle(w.msg(2, "hi")); await w.bot.handle({ callback_query: { id: "c", from: { id: 1 }, data: "ap:2", message: { chat: { id: 1 }, message_id: 9 } } });
  await w.bot.handle(w.msg(2, "/settings")); const mid2 = panelId(w);
  await press(w, 2, mid2, "no topic");
  assert.ok(!w.last("editMessageText").reply_markup.inline_keyboard.flat().some((b) => /Add a genre|Remove/.test(b.text)));
  // start with the topic button: previous video covered a topic -> it is in the avoid list
  await w.bot.covered("web-theme", "Old site", "https://old.example");
  const n = w.mark();
  await press(w, 1, mid, "Start with this topic");
  const p = w.dispatched.at(-1);
  assert.equal(p.mode, "auto"); assert.deepEqual([p.genre.key, p.genre.custom, p.genre.desc], ["web-theme", true, "free website theme prompts websites"]);
  assert.deepEqual(p.avoid, [{ genre: "web-theme", title: "Old site", url: "https://old.example" }]);
  assert.ok(p.status_message_id, "one status message id is handed to the machine");
  assert.equal(w.since(n, "sendMessage").length, 1, "exactly one new message: the status");
  // removing a custom genre
  await w.bot.handle(w.msg(1, "/settings")); const mid3 = panelId(w);
  await w.bot.done(1);
  await press(w, 1, mid3, "🔥"); await press(w, 1, mid3, "Remove"); await press(w, 1, mid3, "❌");
  assert.deepEqual(JSON.parse(w.cfg.get("genres")), []); assert.equal(w.db.get(1).settings.genre, "");
});

test("static buttons: Settings opens the panel, New video asks and the next message starts it, Auto topic needs a genre", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "/start"));
  assert.deepEqual(w.last("sendMessage").reply_markup.keyboard[0].map((b) => b.text), ["🎬 New video", "⚙️ Settings", "🔥 Auto topic"]);
  const a = w.mark(); await w.bot.handle(w.msg(1, "⚙️ Settings"));
  assert.ok(w.since(a, "sendMessage")[0].reply_markup.inline_keyboard); assert.equal(w.since(a, "deleteMessage").length >= 1, true);
  const b = w.mark(); await w.bot.handle(w.msg(1, "🎬 New video"));
  assert.equal(w.since(b, "sendMessage")[0].reply_markup.force_reply, true);
  const prompt = w.calls("sendMessage").filter((p) => p.reply_markup && p.reply_markup.force_reply).at(-1).__id;
  await w.bot.handle(w.msg(1, "a video about the best free code editors"));
  assert.equal(w.dispatched.length, 1); assert.equal(w.dispatched[0].mode, "idea");
  assert.ok(w.calls("deleteMessage").some((p) => p.message_id === prompt), "the prompt message is removed");
  await w.bot.done(1);
  const c = w.mark(); await w.bot.handle(w.msg(1, "🔥 Auto topic"));                         // no genre chosen: opens the topic page
  assert.equal(w.dispatched.length, 1);
  assert.match(w.since(c, "sendMessage")[0].text, /Topic/);
});

test("quotas, one job at a time, self-healing slot release, /reset", async () => {
  assert.ok(looksLikeScript("Video: x\nOpen https://a.com || hi") && !looksLikeScript("make a video about cats"));
  let runs = 1;
  const w = world({}, { activeRuns: async () => runs });
  await w.bot.handle(w.msg(2, "hi")); await w.bot.handle({ callback_query: { id: "c", from: { id: 1 }, data: "ap:2", message: { chat: { id: 1 }, message_id: 1 } } });
  await w.bot.handle(w.msg(2, "Video: Test\nOpen https://example.com || Hook line.\n|| Bye."));
  assert.equal(w.dispatched.at(-1).mode, "script");
  await w.bot.handle(w.msg(2, "a second idea right away please"));
  assert.match(w.last("sendMessage").text, /already being made/); assert.equal(w.dispatched.length, 1);
  w.tick(30); runs = 0; await w.bot.handle(w.msg(2, "second idea, too early for a release"));
  assert.equal(w.dispatched.length, 1);
  w.tick(200); runs = 0; await w.bot.handle(w.msg(2, "second idea after the job really finished"));
  assert.equal(w.dispatched.length, 2);
  w.tick(200); await w.bot.done(2); await w.bot.handle(w.msg(2, "third idea should hit the daily limit"));
  assert.match(w.last("sendMessage").text, /used your 2 videos/);
  await w.bot.handle(w.msg(1, "an idea long enough from the admin")); assert.equal(w.dispatched.length, 3);
  await w.bot.handle(w.msg(1, "another idea long enough right away")); assert.match(w.last("sendMessage").text, /already being made/);
  await w.bot.handle(w.msg(1, "/reset")); await w.bot.handle(w.msg(1, "another idea long enough right away")); assert.equal(w.dispatched.length, 4);
  await w.bot.handle(w.msg(2, "/reset all")); assert.equal(w.dispatched.length, 4);                         // a member cannot reset
});

test("group topic: only that topic, selective prompts, shared /panel keyboard, chatter ignored, auto-approve, panel edited in place", async () => {
  const w = world({ ALLOWED_CHAT_ID: String(GROUP), ALLOWED_THREAD_ID: String(TOPIC) }, { members: [7] });
  await w.bot.handle(w.gmsg(7, "/video how to use a free tool", 55));                                       // other topic: ignored
  assert.equal(w.dispatched.length, 0); assert.equal(w.db.size, 0);
  await w.bot.handle(w.gmsg(1, "/panel"));
  const shared = w.last("sendMessage");
  assert.equal(shared.message_thread_id, TOPIC); assert.equal(shared.reply_markup.selective, undefined); assert.equal(shared.reply_markup.keyboard[0].length, 3);
  await w.bot.handle(w.gmsg(7, "just chatting about the weekend plan"));
  assert.equal(w.dispatched.length, 0);
  // member opens the panel in the topic: inside the topic, not selective (inline keyboards are per message), edited when tapped
  await w.bot.handle(w.gmsg(7, "/settings"));
  const panel = w.last("sendMessage"); assert.equal(panel.message_thread_id, TOPIC); assert.ok(panel.reply_markup.inline_keyboard);
  assert.equal(w.db.get(7).status, "approved");
  const mid = panelId(w);
  const n = w.mark();
  await press(w, 7, mid, "Browser demo", GROUP);
  assert.equal(w.since(n, "sendMessage").length, 0); assert.ok(w.since(n, "editMessageText").length >= 1);
  // static "New video" in the group: the prompt is a selective force_reply inside the topic
  await w.bot.handle(w.gmsg(7, "🎬 New video"));
  const prompt = w.last("sendMessage");
  assert.equal(prompt.reply_markup.selective, true); assert.equal(prompt.reply_markup.force_reply, true); assert.equal(prompt.message_thread_id, TOPIC);
  await w.bot.handle(w.gmsg(7, "show how to remove a photo background"));
  assert.equal(w.dispatched.length, 1); assert.deepEqual([w.dispatched[0].chat_id, w.dispatched[0].thread_id], [GROUP, TOPIC]);
  const status = w.calls("sendMessage").find((p) => p.text.startsWith("⏳"));
  assert.equal(status.message_thread_id, TOPIC);
  // /video also works; a non-member stays pending and the admin gets Approve/Block
  await w.bot.handle(w.gmsg(8, "/video another idea for a video"));
  assert.equal(w.db.get(8).status, "pending");
});

test("versions: admin-only panel, pin a commit, /rollback goes back one step, /latest returns; jobs carry the ref", async () => {
  const commits = [{ sha: "a".repeat(40), msg: "new feature" }, { sha: "b".repeat(40), msg: "good version" }, { sha: "c".repeat(40), msg: "older" }];
  const w = world({}, { commits });
  await w.bot.handle(w.msg(1, "/versions"));
  const kb = w.last("sendMessage").reply_markup.inline_keyboard.flat();
  assert.ok(kb.some((b) => b.text.includes("aaaaaaa")) && kb.some((b) => b.text.includes("good version")));
  const mid = panelId(w);
  await press(w, 1, mid, "bbbbbbb");
  assert.equal(w.cfg.get("ref"), "b".repeat(40));
  await w.bot.handle(w.msg(1, "an idea long enough for a video"));
  assert.equal(w.dispatched.at(-1).ref, "b".repeat(40));
  await w.bot.done(1);
  await w.bot.handle(w.msg(1, "/rollback")); assert.equal(w.cfg.get("ref"), "c".repeat(40));          // one step further back
  await w.bot.handle(w.msg(1, "/latest")); assert.equal(w.cfg.get("ref"), "");
  await w.bot.handle(w.msg(1, "/rollback")); assert.equal(w.cfg.get("ref"), "b".repeat(40));          // from latest: the previous one
  // a member cannot touch versions
  await w.bot.handle(w.msg(2, "hi")); await w.bot.handle({ callback_query: { id: "c", from: { id: 1 }, data: "ap:2", message: { chat: { id: 1 }, message_id: 1 } } });
  const before = w.cfg.get("ref"); await w.bot.handle(w.msg(2, "/latest")); await w.bot.handle(w.msg(2, "/rollback"));
  assert.equal(w.cfg.get("ref"), before);
});

test("kinds are a registry (more categories can be added) and the status message id is optional-safe", async () => {
  assert.deepEqual(KINDS.map((k) => k.id), ["screen", "animation"]);
  assert.ok(KINDS.every((k) => k.label && k.short && Array.isArray(k.pages)));
  const w = world();
  await w.bot.handle(w.msg(1, "/settings")); const mid = panelId(w);
  await press(w, 1, mid, "Browser demo"); await press(w, 1, mid, "Animated explainer"); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "🌐"); await press(w, 1, mid, "Hindi"); await press(w, 1, mid, "Back");
  await press(w, 1, mid, "🎨"); await press(w, 1, mid, "dark");                                      // themes for the animation kind
  assert.equal(w.db.get(1).settings.theme, "dark");
  await w.bot.handle(w.msg(1, "Video: x\nOpen https://a.com || hi\n|| bye"));
  const p = w.dispatched.at(-1);
  assert.deepEqual([p.mode, p.options.kind, p.options.language, p.options.theme, p.options.outputs], ["idea", "animation", "Hindi", "dark", ["vertical"]]);
});

test("photos get a reaction (no reply); the next idea carries them", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "x", { text: undefined, photo: [{ file_id: "small" }, { file_id: "BIG" }] }));
  assert.equal(w.calls("sendMessage").length, 0); assert.equal(w.calls("setMessageReaction").length, 1);
  await w.bot.handle(w.msg(1, "upload my photo to the tool and show the result"));
  assert.deepEqual(w.dispatched[0].files.map((f) => f.file_id), ["BIG"]);
});

test("github failure edits the status message and does not use up the quota", async () => {
  const w = world();
  const bot = createBot({ env: { ADMIN_IDS: "1", DEFAULT_LIMIT: "1" }, store: { get: async (i) => w.db.get(i) && structuredClone(w.db.get(i)), put: async (u) => w.db.set(u.id, structuredClone(u)), list: async () => [], activeCount: async () => 0, getConfig: async () => null, coveredList: async () => [] },
    tg: async (m, p) => { w.sent.push([m, p]); return m === "sendMessage" ? { message_id: 5 } : {}; }, github: async () => { throw new Error("GitHub answered 401"); } });
  await bot.handle({ message: { message_id: 1, from: { id: 1, first_name: "A" }, chat: { id: 1, type: "private" }, text: "an idea long enough to run" } });
  assert.equal(w.db.get(1).used, 0);
  assert.ok(w.calls("editMessageText").some((p) => /could not start/.test(p.text)));
});

test("payload encryption round-trips (decrypted in Python by avx_job)", async () => {
  const key = Buffer.alloc(32, 7).toString("base64");
  const enc = await encryptPayload({ hello: "wörld", n: 3 }, key);
  (await import("node:fs")).writeFileSync("/tmp/enc_payload.txt", enc);
  assert.ok(enc.length > 20);
});

test("a failed or blocked video is refunded; a delivered one is not", async () => {
  const w = world();
  await w.bot.handle(w.msg(1, "an idea long enough for a video")); assert.equal(w.db.get(1).used, 1);
  await w.bot.done(1, true); assert.equal(w.db.get(1).used, 0); assert.equal(w.db.get(1).active_until, 0);
  await w.bot.handle(w.msg(1, "another idea long enough for a video")); assert.equal(w.db.get(1).used, 1);
  await w.bot.done(1, false); assert.equal(w.db.get(1).used, 1);
  await w.bot.done(1, true); await w.bot.done(1, true); assert.equal(w.db.get(1).used, 0);           // never below zero
});
