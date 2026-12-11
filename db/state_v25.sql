-- State DB v25: rooms group-wide (backlog B3 F6; spec 23.5).
-- Every room of a bot (home_bot_id IS NULL) belongs to the federation
-- group; grouprooms.py shares it through groupsettings.py. Marked in
-- setting_dirty (however the change is made):
--   room:<name>                the room row (password hash, flags, closed)
--   room_member:<name> <addr>  membership (role, mute, left)
--   room_post:<name> <gid>     a post; gid = <origin_id>:<that bot's #>
--   room_read:<name> <addr>    read position: {origin: furthest #} (merged
--                              by taking the furthest, never last-wins)
--   room_ban:<name> <addr>     a ban from one room
-- Each bot still numbers posts its own way (seq, next_seq, the member's
-- last_delivered_seq); posts trimmed by [room:*] keep aren't marked.
-- Proxy rows of rooms on same-group peers (federation M4) are removed by
-- grouprooms.py, which knows the group.
ALTER TABLE room_posts ADD COLUMN gid TEXT;
UPDATE room_posts SET gid = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id') || ':' || seq
 WHERE gid IS NULL AND room_id IN (SELECT id FROM rooms WHERE home_bot_id IS NULL);
CREATE UNIQUE INDEX room_posts_gid ON room_posts(room_id, gid);

ALTER TABLE room_members ADD COLUMN read_marks TEXT NOT NULL DEFAULT '{}';
ALTER TABLE room_members ADD COLUMN marks_seq INTEGER NOT NULL DEFAULT 0;

CREATE TRIGGER rooms_dirty_i AFTER INSERT ON rooms WHEN NEW.home_bot_id IS NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room:' || lower(NEW.name)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER rooms_dirty_u AFTER UPDATE OF pw_hash, pw_salt, invite_only, read_only, max_members, ttl_s, closed_at, created_by
  ON rooms WHEN NEW.home_bot_id IS NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room:' || lower(NEW.name)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;

CREATE TRIGGER room_members_dirty_i AFTER INSERT ON room_members
  WHEN (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_member:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = NEW.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER room_members_dirty_u AFTER UPDATE OF role, muted_until, left_at ON room_members
  WHEN (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL
   AND (NEW.role IS NOT OLD.role OR NEW.muted_until IS NOT OLD.muted_until OR NEW.left_at IS NOT OLD.left_at) BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_member:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = NEW.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER room_members_dirty_d AFTER DELETE ON room_members
  WHEN (SELECT home_bot_id FROM rooms WHERE id = OLD.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = OLD.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_member:' || (SELECT lower(name) FROM rooms WHERE id = OLD.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = OLD.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER room_reads_dirty AFTER UPDATE OF read_marks ON room_members
  WHEN NEW.read_marks IS NOT OLD.read_marks AND (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_read:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = NEW.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;

CREATE TRIGGER room_posts_dirty_i AFTER INSERT ON room_posts
  WHEN (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL BEGIN
  UPDATE room_posts SET gid = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id') || ':' || NEW.seq
   WHERE room_id = NEW.room_id AND seq = NEW.seq AND gid IS NULL;
  INSERT INTO setting_dirty (key) SELECT 'room_post:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id) || ' ' || gid
    FROM room_posts WHERE room_id = NEW.room_id AND seq = NEW.seq AND gid IS NOT NULL
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;

CREATE TRIGGER room_bans_dirty_i AFTER INSERT ON bans WHEN NEW.scope = 'room'
   AND (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_ban:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = NEW.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER room_bans_dirty_u AFTER UPDATE OF reason, expires_at, lifted_at ON bans WHEN NEW.scope = 'room'
   AND (SELECT home_bot_id FROM rooms WHERE id = NEW.room_id) IS NULL
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('room_ban:' || (SELECT lower(name) FROM rooms WHERE id = NEW.room_id)
    || ' ' || (SELECT addr FROM users WHERE id = NEW.user_id)) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
