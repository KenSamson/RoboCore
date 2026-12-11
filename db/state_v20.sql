-- State DB v20: audit and full sync (backlog B3 F1a; spec 23.2a).
-- The last audit with each peer, per data area ('' = the audit as a
-- whole), for `sync` and the web System page.
CREATE TABLE sync_audits (
    bot_id  INTEGER NOT NULL REFERENCES bots(id) ON DELETE CASCADE,
    area    TEXT    NOT NULL DEFAULT '',
    at      INTEGER NOT NULL DEFAULT (unixepoch()),
    state   TEXT    NOT NULL,                  -- ok, repaired, failed
    fixed   INTEGER NOT NULL DEFAULT 0,        -- records repaired (here + sent to the peer)
    detail  TEXT,
    PRIMARY KEY (bot_id, area)
);
