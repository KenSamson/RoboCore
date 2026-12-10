-- State DB v12: web accounts (spec 22.7, 22.8; build step W3).
--   web_accounts  one per person who was invited (webinvite); username and
--                 password hash once they've set it up
--   web_codes     one-time codes sent by mesh DM: setup / login / reset.
--                 Only an HMAC of the code is kept (key in secrets/web_secret)
--   web_sessions  signed-in browsers: only a hash of the cookie's token
--   web_trusted   "trust this browser for 30 days": skips the mesh code
--                 (never the password); a hash of that cookie's token

CREATE TABLE web_accounts (
    user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    username     TEXT UNIQUE COLLATE NOCASE,          -- NULL until set up
    pw_hash      TEXT,                                -- scrypt$N$r$p$salt$hash
    pw_set_at    INTEGER,
    created_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    invited_by   TEXT,
    last_login   INTEGER,
    fails        INTEGER NOT NULL DEFAULT 0,          -- wrong passwords in a row
    locked_until INTEGER,
    state        TEXT NOT NULL DEFAULT 'invited'
                 CHECK (state IN ('invited', 'active', 'disabled'))
);

CREATE TABLE web_codes (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose     TEXT NOT NULL CHECK (purpose IN ('setup', 'login', 'reset')),
    code_hash   TEXT NOT NULL,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    expires_at  INTEGER NOT NULL,
    used_at     INTEGER,
    tries       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX web_codes_user ON web_codes(user_id, purpose, created_at);

CREATE TABLE web_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    last_seen   INTEGER NOT NULL DEFAULT (unixepoch()),
    expires_at  INTEGER NOT NULL,
    csrf        TEXT NOT NULL,
    ip          TEXT,
    agent       TEXT
) WITHOUT ROWID;
CREATE INDEX web_sessions_user ON web_sessions(user_id);

CREATE TABLE web_trusted (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    until       INTEGER NOT NULL,
    agent       TEXT
) WITHOUT ROWID;
CREATE INDEX web_trusted_user ON web_trusted(user_id);
