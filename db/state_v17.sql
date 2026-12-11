-- State DB v17: where people have been (owner's ask 2026-12-10). Positions
-- come only from people whose own radio shares them: a MeshCore advert
-- with a location, or a telemetry answer (their radio must allow it).
-- A stay at one place is one row (first_at .. last_at, times heard);
-- moving more than [places] same_m starts a new row. Owners only; kept
-- [places] keep_days. The bot's own position is kept too (source 'self'),
-- for distances on the web pages.

CREATE TABLE positions (
    id        INTEGER PRIMARY KEY,
    pubkey    TEXT NOT NULL,                          -- 64 hex MeshCore key
    user_id   INTEGER REFERENCES users(id) ON DELETE SET NULL,
    lat       REAL NOT NULL,
    lon       REAL NOT NULL,
    alt       REAL,
    source    TEXT NOT NULL,                          -- advert / telemetry / self
    first_at  INTEGER NOT NULL,
    last_at   INTEGER NOT NULL,
    times     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX positions_key  ON positions(pubkey, last_at);
CREATE INDEX positions_user ON positions(user_id, last_at);
CREATE INDEX positions_last ON positions(last_at);
