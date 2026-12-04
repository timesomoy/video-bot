-- Cloudflare D1 schema (run once):  npx wrangler d1 execute videobot --remote --file=schema.sql
CREATE TABLE IF NOT EXISTS users (
  id           INTEGER PRIMARY KEY,          -- Telegram user id
  name         TEXT    DEFAULT '',
  role         TEXT    DEFAULT 'member',     -- 'admin' | 'member'
  status       TEXT    DEFAULT 'pending',    -- 'pending' | 'approved' | 'blocked'
  settings     TEXT    DEFAULT '{}',         -- JSON: template, depth, gender, outputs[], captions, frame, video_type, extras[]
  state        TEXT    DEFAULT '',           -- what the bot is waiting for / which menu is open
  files        TEXT    DEFAULT '[]',         -- photos sent but not used yet (Telegram file_ids)
  files_at     INTEGER DEFAULT 0,
  day          TEXT    DEFAULT '',           -- UTC day of the counter below
  used         INTEGER DEFAULT 0,            -- videos started today
  lim          INTEGER DEFAULT 3,            -- daily limit for this member (admins are unlimited)
  active_until INTEGER DEFAULT 0,            -- a job is running until this unix time (cleared by /done)
  created      INTEGER DEFAULT 0
);

-- the automation's own accounts on websites it had to sign up to (the blob is encrypted by the runner with PAYLOAD_KEY)
CREATE TABLE IF NOT EXISTS accounts (
  domain  TEXT PRIMARY KEY,
  blob    TEXT,
  created INTEGER DEFAULT 0
);

-- small key/value settings: custom genres (JSON) and the pinned code version ("ref", empty = always the latest)
CREATE TABLE IF NOT EXISTS config (
  key   TEXT PRIMARY KEY,
  value TEXT
);

-- topics already covered by auto-topic videos (so the next one is new)
CREATE TABLE IF NOT EXISTS covered (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  genre TEXT,
  title TEXT,
  url   TEXT,
  ts    INTEGER
);
