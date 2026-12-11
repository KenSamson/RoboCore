-- State DB v19: the replication core (backlog B3 F1; spec 23.2).
-- Every group-wide change is one row, numbered per origin bot. `origin`
-- is a bot's own random id ([federation] origin_id), the same on every
-- bot that holds the change. Rows are kept [federation] log_keep_days
-- (by received_at); sync_marks keeps, per origin, the highest seq held
-- without a gap (what HELLO/SYNC tell peers), so trimming loses nothing
-- but the replay window.
CREATE TABLE changes (
    origin       TEXT    NOT NULL,
    seq          INTEGER NOT NULL,
    at           INTEGER NOT NULL,                       -- origin's clock (synced, F0)
    kind         TEXT    NOT NULL,                       -- e.g. profile.set, statrep.add
    key          TEXT    NOT NULL,                       -- what it's about (person key, room name, ...)
    body         TEXT    NOT NULL,                       -- JSON
    received_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    applied      INTEGER NOT NULL DEFAULT 0,             -- 1 = an applier handled it here
    PRIMARY KEY (origin, seq)
);
CREATE INDEX changes_received ON changes(received_at);
CREATE INDEX changes_kind_key ON changes(kind, key);

CREATE TABLE sync_marks (
    origin      TEXT PRIMARY KEY,
    high        INTEGER NOT NULL DEFAULT 0,              -- all of 1..high held (or once held, then trimmed)
    updated_at  INTEGER NOT NULL DEFAULT (unixepoch())
);

ALTER TABLE bots ADD COLUMN origin_id TEXT;              -- a peer's origin id (from its HELLO/SYNC)
