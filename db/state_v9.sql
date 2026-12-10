-- State DB v9: federation (bot <-> bot over LXMF), see docs/federation-build.md.
--   lxmf_queue.kind  'chat' (people) or 'fed' (another RoboCore, title robocore/1)
--   users.role_ts    when the role was last set (last change wins between bots)
--   fed_out          messages to peer bots, queued while a peer is away
--   fed_seen         peer message ids already handled (dedupe)
--   fed_heard        who each peer bot heard over its radio, and when
ALTER TABLE lxmf_queue ADD COLUMN kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'fed'));
DROP INDEX IF EXISTS lxmf_queue_work;
CREATE INDEX lxmf_queue_work ON lxmf_queue(dir, kind, state, id);
ALTER TABLE users ADD COLUMN role_ts INTEGER;

CREATE TABLE fed_out (
    id          TEXT PRIMARY KEY,                -- the message id (UUID hex), also on the wire
    bot_id      INTEGER NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,
    body        TEXT NOT NULL,                   -- the JSON sent
    state       TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'sending', 'sent', 'expired')),
    lxmf_row    INTEGER,
    attempts    INTEGER NOT NULL DEFAULT 0,
    next_try_at INTEGER,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    sent_at     INTEGER
) WITHOUT ROWID;
CREATE INDEX fed_out_work ON fed_out(state, bot_id, created_at);
CREATE INDEX fed_out_lxmf ON fed_out(lxmf_row) WHERE lxmf_row IS NOT NULL;

CREATE TABLE fed_seen (
    id      TEXT PRIMARY KEY,
    bot_id  INTEGER REFERENCES bots(id) ON DELETE CASCADE,
    at      INTEGER NOT NULL DEFAULT (unixepoch())
) WITHOUT ROWID;
CREATE INDEX fed_seen_at ON fed_seen(at);

CREATE TABLE fed_heard (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    bot_id  INTEGER NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    how     TEXT NOT NULL CHECK (how IN ('meshcore', 'rns-radio', 'rns-net')),
    at      INTEGER NOT NULL,
    PRIMARY KEY (user_id, bot_id, how)
) WITHOUT ROWID;
CREATE INDEX fed_heard_at ON fed_heard(at);
