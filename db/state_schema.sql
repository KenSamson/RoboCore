-- RoboCore state database (data/robocore.db), schema version 1.
-- Live data: settings, users, channels, rooms, queued messages and deliveries.
-- The permanent record of traffic is the log database (log_schema.sql).
-- Times are unix seconds (INTEGER). Keys are hex strings.
-- Spec: docs/robocore-spec.md sections 11-16.

-- ---------------------------------------------------------------------------
-- config: INI-style settings.  [topic] field = value
--   topic examples: bot, delivery, logging, playback, users, user-fields,
--                   channel:*  (defaults for every channel), channel:#test,
--                   room:*     (defaults for every room),    room:lobby
-- A channel/room setting is looked up in its own topic first, then in the
-- '*' topic.  Topic and field are case-insensitive, like an INI file.
-- ---------------------------------------------------------------------------
CREATE TABLE config (
    topic       TEXT NOT NULL COLLATE NOCASE,
    field       TEXT NOT NULL COLLATE NOCASE,
    value       TEXT NOT NULL DEFAULT '',
    note        TEXT,                          -- what the setting means / allowed values
    updated_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_by  TEXT,                          -- 'seed', 'owner', a user name, ...
    PRIMARY KEY (topic, field)
) WITHOUT ROWID;
CREATE INDEX config_field      ON config(field);
CREATE INDEX config_value      ON config(value);
CREATE INDEX config_updated_at ON config(updated_at);

-- ---------------------------------------------------------------------------
-- radios: one row per MeshCore companion radio the bot owns.
-- ---------------------------------------------------------------------------
CREATE TABLE radios (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- node name, e.g. RoboCore-One
    port        TEXT NOT NULL,                         -- /dev/serial/by-id/... preferred
    node_key    TEXT UNIQUE,                           -- 64 hex public key
    freq_mhz    REAL,
    bw_khz      REAL,
    sf          INTEGER,
    cr          INTEGER,
    tx_dbm      INTEGER,
    enabled     INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    added_at    INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX radios_enabled ON radios(enabled);

-- ---------------------------------------------------------------------------
-- bots: this bot (is_self = 1) and peer RoboCore bots reached over LXMF.
-- ---------------------------------------------------------------------------
CREATE TABLE bots (
    id                  INTEGER PRIMARY KEY,
    tag                 TEXT NOT NULL UNIQUE COLLATE NOCASE,   -- short, e.g. KC
    lxmf_hash           TEXT UNIQUE,                           -- 32 hex
    name                TEXT,
    is_self             INTEGER NOT NULL DEFAULT 0 CHECK (is_self IN (0, 1)),
    trust               TEXT NOT NULL DEFAULT 'peer'
                        CHECK (trust IN ('self', 'peer', 'paused', 'blocked')),
    version             TEXT,
    capabilities        TEXT,                                  -- JSON
    max_msgs_per_min    INTEGER,
    max_bytes_per_hour  INTEGER,
    added_at            INTEGER NOT NULL DEFAULT (unixepoch()),
    last_seen           INTEGER
);
CREATE UNIQUE INDEX bots_one_self ON bots(is_self) WHERE is_self = 1;
CREATE INDEX bots_trust     ON bots(trust);
CREATE INDEX bots_last_seen ON bots(last_seen);

-- ---------------------------------------------------------------------------
-- users: everyone the bot knows.  Identity is the key, never the name.
-- ---------------------------------------------------------------------------
CREATE TABLE users (
    id              INTEGER PRIMARY KEY,
    kind            TEXT NOT NULL CHECK (kind IN ('meshcore', 'lxmf', 'remote')),
    pubkey          TEXT UNIQUE,            -- meshcore: 64 hex
    lxmf_hash       TEXT UNIQUE,            -- lxmf: 32 hex
    home_bot_id     INTEGER REFERENCES bots(id) ON DELETE CASCADE,  -- remote users
    remote_id       TEXT,                   -- the id their bot gave them
    name            TEXT NOT NULL,          -- last name heard (advert / announce); a label only
    alias           TEXT UNIQUE COLLATE NOCASE,   -- optional short name chosen by user/owner
    role            TEXT NOT NULL DEFAULT 'user'
                    CHECK (role IN ('owner', 'admin', 'user', 'guest', 'blocked')),
    share           INTEGER NOT NULL DEFAULT 0 CHECK (share IN (0, 1)),    -- listed to peer bots
    receipts        INTEGER NOT NULL DEFAULT 0 CHECK (receipts IN (0, 1)),
    parked          INTEGER NOT NULL DEFAULT 0 CHECK (parked IN (0, 1)),   -- delivery paused
    first_seen      INTEGER NOT NULL DEFAULT (unixepoch()),
    last_heard      INTEGER,
    last_radio_id   INTEGER REFERENCES radios(id) ON DELETE SET NULL,
    CHECK (pubkey IS NOT NULL OR lxmf_hash IS NOT NULL OR remote_id IS NOT NULL)
);
CREATE UNIQUE INDEX users_remote ON users(home_bot_id, remote_id) WHERE remote_id IS NOT NULL;
CREATE INDEX users_kind       ON users(kind);
CREATE INDEX users_name       ON users(name COLLATE NOCASE);
CREATE INDEX users_role       ON users(role);
CREATE INDEX users_share      ON users(share);
CREATE INDEX users_parked     ON users(parked);
CREATE INDEX users_last_heard ON users(last_heard);
CREATE INDEX users_home_bot   ON users(home_bot_id);

-- user_info: optional profile fields a user chose to give (set/clear commands).
-- Allowed fields are listed in config topic 'user-fields'.
--   visibility: private = only the user and the owner
--               local   = anyone on this bot (whois)
--               shared  = also peer bots (only if users.share = 1)
CREATE TABLE user_info (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    field       TEXT NOT NULL COLLATE NOCASE,
    value       TEXT NOT NULL,
    visibility  TEXT NOT NULL DEFAULT 'local'
                CHECK (visibility IN ('private', 'local', 'shared')),
    updated_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (user_id, field)
) WITHOUT ROWID;
CREATE INDEX user_info_field_value ON user_info(field, value COLLATE NOCASE);
CREATE INDEX user_info_visibility  ON user_info(visibility);
CREATE INDEX user_info_updated_at  ON user_info(updated_at);

-- contacts_seen: what each radio has heard (adverts) and holds as contacts.
CREATE TABLE contacts_seen (
    radio_id     INTEGER NOT NULL REFERENCES radios(id) ON DELETE CASCADE,
    pubkey       TEXT NOT NULL,
    name         TEXT,
    type         INTEGER,                 -- 1 chat, 2 repeater, 3 room, 4 sensor
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    last_advert  INTEGER,
    lat          REAL,
    lon          REAL,
    path_len     INTEGER,
    on_radio     INTEGER NOT NULL DEFAULT 0 CHECK (on_radio IN (0, 1)),
    updated_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (radio_id, pubkey)
);
CREATE INDEX contacts_seen_pubkey      ON contacts_seen(pubkey);
CREATE INDEX contacts_seen_name        ON contacts_seen(name COLLATE NOCASE);
CREATE INDEX contacts_seen_type        ON contacts_seen(type);
CREATE INDEX contacts_seen_user        ON contacts_seen(user_id);
CREATE INDEX contacts_seen_last_advert ON contacts_seen(last_advert);
CREATE INDEX contacts_seen_on_radio    ON contacts_seen(on_radio);

-- ---------------------------------------------------------------------------
-- channels: MeshCore group channels on each radio.  Settings (description,
-- logged, playback, ...) live in config under topic 'channel:<name>'.
-- The secret itself is never stored here (it stays in secrets/); secret_fp is
-- the first 8 hex of sha256(secret), enough to tell two secrets apart.
-- ---------------------------------------------------------------------------
CREATE TABLE channels (
    id          INTEGER PRIMARY KEY,
    radio_id    INTEGER NOT NULL REFERENCES radios(id) ON DELETE CASCADE,
    name        TEXT NOT NULL COLLATE NOCASE,
    kind        TEXT NOT NULL CHECK (kind IN ('public', 'hashtag', 'private')),
    slot        INTEGER,
    secret_fp   TEXT,
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    first_seen  INTEGER NOT NULL DEFAULT (unixepoch()),
    last_heard  INTEGER,
    UNIQUE (radio_id, name)
);
CREATE INDEX channels_name       ON channels(name);
CREATE INDEX channels_kind       ON channels(kind);
CREATE INDEX channels_slot       ON channels(slot);
CREATE INDEX channels_active     ON channels(active);
CREATE INDEX channels_last_heard ON channels(last_heard);

-- channel_members: users known to be in a channel.  Needed before playing
-- back a *private* channel to someone by DM.
--   via: owner    = added by the owner
--        verified = posted a one-time code in the channel (proves the secret)
--        seen     = name matched a channel post (hint only, not proof)
CREATE TABLE channel_members (
    channel_id       INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    via              TEXT NOT NULL CHECK (via IN ('owner', 'verified', 'seen')),
    name_in_channel  TEXT,
    added_at         INTEGER NOT NULL DEFAULT (unixepoch()),
    last_post        INTEGER,
    PRIMARY KEY (channel_id, user_id)
) WITHOUT ROWID;
CREATE INDEX channel_members_user ON channel_members(user_id);
CREATE INDEX channel_members_via  ON channel_members(via);
CREATE INDEX channel_members_name ON channel_members(name_in_channel COLLATE NOCASE);

-- verify_codes: one-time codes for proving channel membership.
CREATE TABLE verify_codes (
    channel_id  INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    code        TEXT NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    expires_at  INTEGER NOT NULL,
    used_at     INTEGER,
    PRIMARY KEY (channel_id, code)
) WITHOUT ROWID;
CREATE INDEX verify_codes_user    ON verify_codes(user_id);
CREATE INDEX verify_codes_expires ON verify_codes(expires_at);

-- ---------------------------------------------------------------------------
-- rooms: bot-hosted rooms.  Settings (description, logged, ...) live in
-- config under topic 'room:<name>'.  home_bot_id NULL = hosted here.
-- ---------------------------------------------------------------------------
CREATE TABLE rooms (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL COLLATE NOCASE,
    home_bot_id     INTEGER REFERENCES bots(id) ON DELETE CASCADE,
    remote_room_id  TEXT,
    pw_hash         TEXT,                   -- salted hash; NULL = no password
    pw_salt         TEXT,
    invite_only     INTEGER NOT NULL DEFAULT 0 CHECK (invite_only IN (0, 1)),
    read_only       INTEGER NOT NULL DEFAULT 0 CHECK (read_only IN (0, 1)),
    max_members     INTEGER,
    ttl_s           INTEGER,
    next_seq        INTEGER NOT NULL DEFAULT 1,
    created_by      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at      INTEGER NOT NULL DEFAULT (unixepoch()),
    closed_at       INTEGER
);
CREATE UNIQUE INDEX rooms_home_name ON rooms(IFNULL(home_bot_id, 0), name);
CREATE INDEX rooms_name       ON rooms(name);
CREATE INDEX rooms_home_bot   ON rooms(home_bot_id);
CREATE INDEX rooms_created_by ON rooms(created_by);
CREATE INDEX rooms_closed_at  ON rooms(closed_at);

-- room_members: membership plus the per-member cursor (like the room
-- server's sync_since, but on disk).
CREATE TABLE room_members (
    room_id             INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    user_id             INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role                TEXT NOT NULL DEFAULT 'member'
                        CHECK (role IN ('owner', 'member', 'reader')),
    last_delivered_seq  INTEGER NOT NULL DEFAULT 0,
    muted_until         INTEGER,
    joined_at           INTEGER NOT NULL DEFAULT (unixepoch()),
    left_at             INTEGER,
    PRIMARY KEY (room_id, user_id)
) WITHOUT ROWID;
CREATE INDEX room_members_user    ON room_members(user_id);
CREATE INDEX room_members_role    ON room_members(role);
CREATE INDEX room_members_cursor  ON room_members(room_id, last_delivered_seq);
CREATE INDEX room_members_left_at ON room_members(left_at);

-- ---------------------------------------------------------------------------
-- playback_requests: 'last' / 'days' commands (rate limits, 'stop').
-- ---------------------------------------------------------------------------
CREATE TABLE playback_requests (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_kind  TEXT NOT NULL CHECK (target_kind IN ('channel', 'room')),
    channel_id   INTEGER REFERENCES channels(id) ON DELETE CASCADE,
    room_id      INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
    mode         TEXT NOT NULL CHECK (mode IN ('last', 'days')),
    n            INTEGER NOT NULL CHECK (n > 0),
    matched      INTEGER,                -- messages found
    queued       INTEGER,                -- messages queued (after the cap)
    state        TEXT NOT NULL DEFAULT 'queued'
                 CHECK (state IN ('queued', 'sending', 'done', 'stopped', 'failed')),
    created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    finished_at  INTEGER,
    CHECK ((target_kind = 'channel' AND channel_id IS NOT NULL)
        OR (target_kind = 'room' AND room_id IS NOT NULL))
);
CREATE INDEX playback_user_time ON playback_requests(user_id, created_at);
CREATE INDEX playback_state     ON playback_requests(state);
CREATE INDEX playback_channel   ON playback_requests(channel_id);
CREATE INDEX playback_room      ON playback_requests(room_id);

-- ---------------------------------------------------------------------------
-- messages + deliveries: the delivery engine's queue.
-- One message, one delivery per recipient.  Delivered/expired rows are
-- removed after a grace period; the log DB keeps the permanent record.
-- ---------------------------------------------------------------------------
CREATE TABLE messages (
    id               TEXT PRIMARY KEY,      -- UUID
    kind             TEXT NOT NULL
                     CHECK (kind IN ('dm', 'room', 'chan', 'playback', 'receipt', 'system', 'reply')),
    origin_bot_id    INTEGER REFERENCES bots(id) ON DELETE SET NULL,   -- NULL = here
    author_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    author_label     TEXT,                  -- as shown: 'alice', 'alice@KC'
    room_id          INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
    room_seq         INTEGER,
    channel_id       INTEGER REFERENCES channels(id) ON DELETE SET NULL,
    request_id       INTEGER REFERENCES playback_requests(id) ON DELETE CASCADE,
    text             TEXT NOT NULL,
    sender_ts        INTEGER,
    priority         INTEGER NOT NULL DEFAULT 2,   -- 0 highest
    created_at       INTEGER NOT NULL DEFAULT (unixepoch()),
    expires_at       INTEGER
) WITHOUT ROWID;
CREATE UNIQUE INDEX messages_room_seq ON messages(room_id, room_seq) WHERE room_id IS NOT NULL;
CREATE INDEX messages_kind        ON messages(kind);
CREATE INDEX messages_author      ON messages(author_id);
CREATE INDEX messages_origin_bot  ON messages(origin_bot_id);
CREATE INDEX messages_channel     ON messages(channel_id);
CREATE INDEX messages_request     ON messages(request_id);
CREATE INDEX messages_created_at  ON messages(created_at);
CREATE INDEX messages_expires_at  ON messages(expires_at);

CREATE TABLE deliveries (
    id                INTEGER PRIMARY KEY,  -- also the order within a recipient's queue
    message_id        TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    recipient_id      INTEGER REFERENCES users(id) ON DELETE CASCADE,
    recipient_bot_id  INTEGER REFERENCES bots(id) ON DELETE CASCADE,
    transport         TEXT NOT NULL CHECK (transport IN ('meshcore', 'lxmf')),
    radio_id          INTEGER REFERENCES radios(id) ON DELETE SET NULL,
    priority          INTEGER NOT NULL DEFAULT 2,
    state             TEXT NOT NULL DEFAULT 'queued'
                      CHECK (state IN ('queued', 'inflight', 'acked', 'held', 'parked',
                                       'failed', 'expired', 'cancelled')),
    attempts          INTEGER NOT NULL DEFAULT 0,
    route             TEXT CHECK (route IN ('direct', 'flood')),
    ack_code          TEXT,
    sent_ts           INTEGER,              -- timestamp used on air (reused on resend)
    next_try_at       INTEGER,
    last_error        TEXT,
    created_at        INTEGER NOT NULL DEFAULT (unixepoch()),
    sent_at           INTEGER,
    delivered_at      INTEGER,
    rtt_ms            INTEGER,
    CHECK (recipient_id IS NOT NULL OR recipient_bot_id IS NOT NULL)
);
CREATE UNIQUE INDEX deliveries_once ON deliveries(message_id, IFNULL(recipient_id, 0), IFNULL(recipient_bot_id, 0));
CREATE INDEX deliveries_recipient_queue ON deliveries(recipient_id, state, priority, id);
CREATE INDEX deliveries_bot_queue       ON deliveries(recipient_bot_id, state, priority, id);
CREATE INDEX deliveries_due             ON deliveries(state, next_try_at);
CREATE INDEX deliveries_ack_code        ON deliveries(ack_code);
CREATE INDEX deliveries_radio           ON deliveries(radio_id);
CREATE INDEX deliveries_delivered_at    ON deliveries(delivered_at);
CREATE INDEX deliveries_created_at      ON deliveries(created_at);

-- ---------------------------------------------------------------------------
-- chan_links: private channel links to peer bots.
-- ---------------------------------------------------------------------------
CREATE TABLE chan_links (
    id              INTEGER PRIMARY KEY,
    channel_id      INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    peer_bot_id     INTEGER NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    peer_link_name  TEXT NOT NULL,
    direction       TEXT NOT NULL DEFAULT 'both' CHECK (direction IN ('both', 'in', 'out')),
    enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at      INTEGER NOT NULL DEFAULT (unixepoch()),
    UNIQUE (channel_id, peer_bot_id)
);
CREATE INDEX chan_links_peer    ON chan_links(peer_bot_id);
CREATE INDEX chan_links_enabled ON chan_links(enabled);

-- seen_ids: de-duplication (MeshCore resends, LXMF ids, protocol UUIDs).
CREATE TABLE seen_ids (
    source      TEXT NOT NULL,      -- 'meshcore', 'lxmf', 'fed'
    id          TEXT NOT NULL,
    first_seen  INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (source, id)
) WITHOUT ROWID;
CREATE INDEX seen_ids_first_seen ON seen_ids(first_seen);

-- ---------------------------------------------------------------------------
-- Views
-- ---------------------------------------------------------------------------

-- Effective config for each channel: own topic first, then channel:*.
CREATE VIEW v_channel_info AS
SELECT c.id, c.name, c.kind, c.slot, r.name AS radio, c.active, c.last_heard,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'description'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'description')) AS description,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'logged'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'logged'))      AS logged,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'keep'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'keep'))        AS keep,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'playback'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'playback'))    AS playback,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'commands'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'commands'))    AS commands
FROM channels c JOIN radios r ON r.id = c.radio_id;

-- Same for rooms.
CREATE VIEW v_room_info AS
SELECT ro.id, ro.name, b.tag AS home_bot, ro.read_only, ro.invite_only, ro.closed_at,
       (SELECT COUNT(*) FROM room_members m WHERE m.room_id = ro.id AND m.left_at IS NULL) AS members,
       COALESCE((SELECT value FROM config WHERE topic = 'room:' || ro.name AND field = 'description'),
                (SELECT value FROM config WHERE topic = 'room:*'          AND field = 'description')) AS description,
       COALESCE((SELECT value FROM config WHERE topic = 'room:' || ro.name AND field = 'logged'),
                (SELECT value FROM config WHERE topic = 'room:*'          AND field = 'logged'))      AS logged,
       COALESCE((SELECT value FROM config WHERE topic = 'room:' || ro.name AND field = 'keep'),
                (SELECT value FROM config WHERE topic = 'room:*'          AND field = 'keep'))        AS keep,
       COALESCE((SELECT value FROM config WHERE topic = 'room:' || ro.name AND field = 'playback'),
                (SELECT value FROM config WHERE topic = 'room:*'          AND field = 'playback'))    AS playback
FROM rooms ro LEFT JOIN bots b ON b.id = ro.home_bot_id;

-- Config as INI-style lines, for a quick look: SELECT line FROM v_config_ini;
CREATE VIEW v_config_ini AS
SELECT topic, field,
       '[' || topic || '] ' || field || ' = ' || value
           || CASE WHEN note IS NOT NULL AND note <> '' THEN '    ; ' || note ELSE '' END AS line
FROM config ORDER BY topic, field;

-- Each user's queue at a glance.
CREATE VIEW v_queue AS
SELECT d.id, COALESCE(u.alias, u.name, b.tag) AS recipient, m.kind, d.state, d.attempts,
       d.route, datetime(d.next_try_at, 'unixepoch', 'localtime') AS next_try,
       substr(m.text, 1, 40) AS text
FROM deliveries d
JOIN messages m ON m.id = d.message_id
LEFT JOIN users u ON u.id = d.recipient_id
LEFT JOIN bots  b ON b.id = d.recipient_bot_id
WHERE d.state IN ('queued', 'inflight', 'held', 'parked');
