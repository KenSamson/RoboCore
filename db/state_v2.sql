-- RoboCore state database: schema version 2 (upgrade from 1).
-- Channel passwords, bans, and channel membership by password.

-- Channel password: anyone who knows it can become a member (playback,
-- relays). Not strong security, better than wide open. Stored as a salted
-- hash (PBKDF2-SHA256), never as plain text. It doesn't change who can
-- *read* the channel on air -- that is the MeshCore channel secret.
ALTER TABLE channels ADD COLUMN pw_hash   TEXT;
ALTER TABLE channels ADD COLUMN pw_salt   TEXT;
ALTER TABLE channels ADD COLUMN pw_set_at INTEGER;
CREATE INDEX channels_has_pw ON channels(pw_hash IS NOT NULL);

-- channel_members: add via = 'password'.  (A CHECK can't be altered in
-- SQLite, so the table is rebuilt.)
CREATE TABLE channel_members_v2 (
    channel_id       INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    user_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    via              TEXT NOT NULL CHECK (via IN ('owner', 'password', 'verified', 'seen')),
    name_in_channel  TEXT,
    added_at         INTEGER NOT NULL DEFAULT (unixepoch()),
    last_post        INTEGER,
    PRIMARY KEY (channel_id, user_id)
) WITHOUT ROWID;
INSERT INTO channel_members_v2 SELECT channel_id, user_id, via, name_in_channel, added_at, last_post
  FROM channel_members;
DROP TABLE channel_members;
ALTER TABLE channel_members_v2 RENAME TO channel_members;
CREATE INDEX channel_members_user ON channel_members(user_id);
CREATE INDEX channel_members_via  ON channel_members(via);
CREATE INDEX channel_members_name ON channel_members(name_in_channel COLLATE NOCASE);

-- bans: who may not become (or stay) a member of what.
--   scope all     = every channel and room on this bot
--         channel = one channel (channel_id)
--         room    = one room (room_id)
-- A ban is active while lifted_at IS NULL and (expires_at IS NULL or in
-- the future).  Banning also removes the membership.  A ban can't stop
-- someone who has a channel's secret from reading it on air; only a new
-- secret does that.  (users.role = 'blocked' is stronger: the bot ignores
-- that person entirely.)
CREATE TABLE bans (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    scope       TEXT NOT NULL CHECK (scope IN ('all', 'channel', 'room')),
    channel_id  INTEGER REFERENCES channels(id) ON DELETE CASCADE,
    room_id     INTEGER REFERENCES rooms(id) ON DELETE CASCADE,
    reason      TEXT,
    banned_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    expires_at  INTEGER,                    -- NULL = until lifted
    lifted_at   INTEGER,
    lifted_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    CHECK ((scope = 'all'     AND channel_id IS NULL     AND room_id IS NULL)
        OR (scope = 'channel' AND channel_id IS NOT NULL AND room_id IS NULL)
        OR (scope = 'room'    AND room_id IS NOT NULL    AND channel_id IS NULL))
);
CREATE UNIQUE INDEX bans_one_open ON bans(user_id, scope, IFNULL(channel_id, 0), IFNULL(room_id, 0))
    WHERE lifted_at IS NULL;
CREATE INDEX bans_user       ON bans(user_id, lifted_at);
CREATE INDEX bans_channel    ON bans(channel_id) WHERE channel_id IS NOT NULL;
CREATE INDEX bans_room       ON bans(room_id)    WHERE room_id IS NOT NULL;
CREATE INDEX bans_scope      ON bans(scope);
CREATE INDEX bans_expires_at ON bans(expires_at);
CREATE INDEX bans_lifted_at  ON bans(lifted_at);
CREATE INDEX bans_banned_by  ON bans(banned_by);
CREATE INDEX bans_created_at ON bans(created_at);

-- Active bans, readable.
CREATE VIEW v_bans AS
SELECT b.id, u.name AS user, substr(u.pubkey, 1, 12) AS key, b.scope,
       COALESCE(c.name, r.name, '(everything)') AS target, b.reason,
       bb.name AS banned_by, datetime(b.created_at, 'unixepoch', 'localtime') AS since,
       CASE WHEN b.expires_at IS NULL THEN 'until lifted'
            ELSE datetime(b.expires_at, 'unixepoch', 'localtime') END AS until
FROM bans b
JOIN users u ON u.id = b.user_id
LEFT JOIN channels c ON c.id = b.channel_id
LEFT JOIN rooms r ON r.id = b.room_id
LEFT JOIN users bb ON bb.id = b.banned_by
WHERE b.lifted_at IS NULL AND (b.expires_at IS NULL OR b.expires_at > unixepoch());

-- v_channel_info gains password and join policy.
DROP VIEW v_channel_info;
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
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'join'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'join'))        AS join_policy,
       c.pw_hash IS NOT NULL AS has_password,
       (SELECT COUNT(*) FROM channel_members m WHERE m.channel_id = c.id) AS members,
       (SELECT COUNT(*) FROM bans b WHERE b.channel_id = c.id AND b.lifted_at IS NULL
          AND (b.expires_at IS NULL OR b.expires_at > unixepoch())) AS bans,
       COALESCE((SELECT value FROM config WHERE topic = 'channel:' || c.name AND field = 'commands'),
                (SELECT value FROM config WHERE topic = 'channel:*'         AND field = 'commands'))    AS commands
FROM channels c JOIN radios r ON r.id = c.radio_id;
