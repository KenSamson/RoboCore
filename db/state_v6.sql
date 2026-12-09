-- State DB v6: bot-hosted rooms (spec sections 7 and 15).
--   room_posts               every post, numbered per room (seq); the last
--                            [room:*] keep are held for catch-up and playback
--                            whether or not the room is logged
--   users.current_room_id    set by `use lobby`: plain text then posts there
--   messages.reported_at     when the author got the post's delivery summary
CREATE TABLE room_posts (
    room_id       INTEGER NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    seq           INTEGER NOT NULL,
    author_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    author_label  TEXT NOT NULL,
    text          TEXT NOT NULL,
    ts            INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (room_id, seq)
) WITHOUT ROWID;
CREATE INDEX room_posts_ts     ON room_posts(room_id, ts);
CREATE INDEX room_posts_author ON room_posts(author_id);

ALTER TABLE users ADD COLUMN current_room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL;
CREATE INDEX users_current_room ON users(current_room_id) WHERE current_room_id IS NOT NULL;

ALTER TABLE messages ADD COLUMN reported_at INTEGER;
