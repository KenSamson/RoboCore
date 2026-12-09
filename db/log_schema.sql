-- RoboCore log database (data/robocore-log.db), schema version 1.
-- Append-only record of traffic, kept forever (no trimming yet).
-- Self-contained: names are stored as text, so a copy of this file alone is
-- enough for searches and weekly recaps.  Times are unix seconds.
-- Spec: docs/robocore-spec.md section 16.

-- ---------------------------------------------------------------------------
-- events: one row per thing that happened.
--   kind       chan | dm | room | cmd | reply | report | playback | receipt |
--              ack | retry | noack | advert | relay | fed | config | system
--   direction  in | out | sys
--   text       message text; NULL when the channel/room is not logged
--              (metadata only, see config [logging] unlogged)
--   info       JSON for anything else (ack code, rtt, attempt, request id...)
-- ---------------------------------------------------------------------------
CREATE TABLE events (
    id          INTEGER PRIMARY KEY,
    ts          INTEGER NOT NULL,           -- bot clock
    sender_ts   INTEGER,                    -- sender's own timestamp, if any
    kind        TEXT NOT NULL,
    direction   TEXT NOT NULL CHECK (direction IN ('in', 'out', 'sys')),
    transport   TEXT,                       -- meshcore | lxmf
    radio       TEXT,                       -- radio name
    channel     TEXT,                       -- channel name (chan events)
    room        TEXT,                       -- room name (room events)
    room_seq    INTEGER,
    peer_key    TEXT,                       -- full key or prefix of the other party
    peer_name   TEXT,                       -- name as seen/shown
    bot         TEXT,                       -- peer bot tag for federated traffic
    msg_id      TEXT,                       -- message UUID / ack code, to tie events together
    path_len    INTEGER,
    snr         REAL,
    text        TEXT,
    info        TEXT                        -- JSON
);
CREATE INDEX events_ts           ON events(ts);
CREATE INDEX events_kind_ts      ON events(kind, ts);
CREATE INDEX events_direction_ts ON events(direction, ts);
CREATE INDEX events_channel_ts   ON events(channel, ts) WHERE channel IS NOT NULL;
CREATE INDEX events_room_ts      ON events(room, ts)    WHERE room IS NOT NULL;
CREATE INDEX events_room_seq     ON events(room, room_seq) WHERE room IS NOT NULL;
CREATE INDEX events_peer_key_ts  ON events(peer_key, ts);
CREATE INDEX events_peer_name_ts ON events(peer_name COLLATE NOCASE, ts);
CREATE INDEX events_bot_ts       ON events(bot, ts)     WHERE bot IS NOT NULL;
CREATE INDEX events_msg_id       ON events(msg_id)      WHERE msg_id IS NOT NULL;
CREATE INDEX events_radio_ts     ON events(radio, ts);
CREATE INDEX events_transport_ts ON events(transport, ts);
CREATE INDEX events_sender_ts    ON events(sender_ts);

-- Full-text search over message text (words, prefixes, phrases).
--   SELECT e.* FROM events_fts f JOIN events e ON e.id = f.rowid
--   WHERE events_fts MATCH 'antenna' ORDER BY e.ts;
CREATE VIRTUAL TABLE events_fts USING fts5(
    text,
    content = 'events',
    content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TRIGGER events_ai AFTER INSERT ON events WHEN new.text IS NOT NULL BEGIN
    INSERT INTO events_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER events_ad AFTER DELETE ON events WHEN old.text IS NOT NULL BEGIN
    INSERT INTO events_fts(events_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER events_au AFTER UPDATE OF text ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, text)
        SELECT 'delete', old.id, old.text WHERE old.text IS NOT NULL;
    INSERT INTO events_fts(rowid, text)
        SELECT new.id, new.text WHERE new.text IS NOT NULL;
END;

-- ---------------------------------------------------------------------------
-- recaps: summaries produced from the log (weekly recap, by a script or AI).
-- ---------------------------------------------------------------------------
CREATE TABLE recaps (
    id            INTEGER PRIMARY KEY,
    scope         TEXT NOT NULL CHECK (scope IN ('channel', 'room', 'all')),
    name          TEXT,                     -- channel/room name; NULL for 'all'
    period_start  INTEGER NOT NULL,
    period_end    INTEGER NOT NULL,
    events        INTEGER,                  -- how many events it covered
    created_at    INTEGER NOT NULL DEFAULT (unixepoch()),
    created_by    TEXT,                     -- 'owner', 'script', model name...
    text          TEXT NOT NULL,
    CHECK (period_end >= period_start)
);
CREATE INDEX recaps_scope_name_period ON recaps(scope, name, period_start);
CREATE INDEX recaps_period_end        ON recaps(period_end);
CREATE INDEX recaps_created_at        ON recaps(created_at);

-- ---------------------------------------------------------------------------
-- Views (local time, for people and for recap prompts)
-- ---------------------------------------------------------------------------
CREATE VIEW v_events AS
SELECT id, datetime(ts, 'unixepoch', 'localtime') AS time, kind, direction,
       COALESCE(channel, room) AS place, peer_name, text, info
FROM events;

-- Logged channel/room messages, ready for 'last N' / 'days N' and recaps.
CREATE VIEW v_messages AS
SELECT id, ts, datetime(ts, 'unixepoch', 'localtime') AS time,
       CASE WHEN channel IS NOT NULL THEN 'channel' ELSE 'room' END AS scope,
       COALESCE(channel, room) AS place, peer_name AS author, text
FROM events
WHERE kind IN ('chan', 'room') AND direction = 'in' AND text IS NOT NULL;

-- Per place, per day counts (metadata rows included).
CREATE VIEW v_daily_counts AS
SELECT date(ts, 'unixepoch', 'localtime') AS day, kind,
       COALESCE(channel, room) AS place, COUNT(*) AS n,
       COUNT(DISTINCT peer_name) AS people
FROM events
WHERE kind IN ('chan', 'room', 'dm')
GROUP BY day, kind, place;
