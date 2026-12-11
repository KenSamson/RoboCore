-- State DB v13: talk from the web (spec 22.13, build step T1).
--   web_actions  a post someone asked for on the web (a room or a channel).
--                The web only writes the request; the listener runs it as
--                if the person had sent it over the mesh and writes back
--                the state and the reply. Rows are deleted after a day
--                (the post itself is in the log).

CREATE TABLE web_actions (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('room', 'channel')),
    target      TEXT NOT NULL,                       -- room as listed (net, net@Two) or channel
    text        TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'queued'
                CHECK (state IN ('queued', 'running', 'done', 'refused', 'failed')),
    result      TEXT,                                -- the reply the mesh would have given
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    done_at     INTEGER
);
CREATE INDEX web_actions_state ON web_actions(state, id);
CREATE INDEX web_actions_user  ON web_actions(user_id, kind, done_at);
CREATE INDEX web_actions_target ON web_actions(kind, target, done_at);
