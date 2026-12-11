-- State DB v15: web_actions may also be a 'read' (spec 22.13.3, T3): the
-- web asks the listener for a channel's lines the way `last` gets them
-- (unlogged channels live only in the listener's memory). The listener
-- writes them to `result`; the web reads them once and deletes the row.

CREATE TABLE web_actions_v15 (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('room', 'channel', 'read')),
    target      TEXT NOT NULL,
    text        TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'queued'
                CHECK (state IN ('queued', 'running', 'done', 'refused', 'failed')),
    result      TEXT,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    done_at     INTEGER
);
INSERT INTO web_actions_v15 SELECT * FROM web_actions;
DROP TABLE web_actions;
ALTER TABLE web_actions_v15 RENAME TO web_actions;
CREATE INDEX web_actions_state ON web_actions(state, id);
CREATE INDEX web_actions_user  ON web_actions(user_id, kind, done_at);
CREATE INDEX web_actions_target ON web_actions(kind, target, done_at);
