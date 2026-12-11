-- State DB v16: web_actions may also be a room 'join' or 'leave' (spec
-- 22.13, T4). The kinds are checked in webtalk.py from now on, so the next
-- one needs no table rebuild. A join's password is in `text` only until
-- the listener has run it (then blanked).

CREATE TABLE web_actions_v16 (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,                       -- room / channel / read / join / leave
    target      TEXT NOT NULL,
    text        TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'queued'
                CHECK (state IN ('queued', 'running', 'done', 'refused', 'failed')),
    result      TEXT,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    done_at     INTEGER
);
INSERT INTO web_actions_v16 SELECT * FROM web_actions;
DROP TABLE web_actions;
ALTER TABLE web_actions_v16 RENAME TO web_actions;
CREATE INDEX web_actions_state ON web_actions(state, id);
CREATE INDEX web_actions_user  ON web_actions(user_id, kind, done_at);
CREATE INDEX web_actions_target ON web_actions(kind, target, done_at);
