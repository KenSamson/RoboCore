-- State DB v14: a short copy of shared rooms on the bots that visit them
-- (spec 22.13, T4 part). Posts of a room hosted on a peer bot that pass
-- through here are kept in room_posts under the proxy room (the newest 50
-- only; the home bot has the rest). shared_seen says, per person here,
-- the newest post of that room they were sent: the web shows them the
-- copy up to there, so nobody sees posts that weren't meant for them.

CREATE TABLE shared_seen (
    room_id   INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    last_seq  INTEGER NOT NULL,
    at        INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (room_id, user_id)
) WITHOUT ROWID;
