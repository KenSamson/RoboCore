-- State DB v27: who heard whom, group-wide (backlog B3 F8; spec 23.3).
-- group_heard: per person and bot (origin id): when and how that bot last
-- heard them, the name it heard, and (if [federation] share_places) the
-- position it got itself. Each bot writes only its own rows (at most
-- every 30 min per person, federation.heard()); the trigger marks them
-- (heard:<addr> <origin>) and groupheard.py shares them through the group
-- layer; peers' rows land here and in fed_heard (which `where`, route()
-- and hand-over read). HEARD stays for peers outside the group.
CREATE TABLE group_heard (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    origin   TEXT NOT NULL,
    how      TEXT NOT NULL CHECK (how IN ('meshcore', 'rns-radio', 'rns-net')),
    at       INTEGER NOT NULL,
    name     TEXT,
    place    TEXT,                      -- JSON [lat, lon, alt, source, at] or NULL
    PRIMARY KEY (user_id, origin)
) WITHOUT ROWID;
CREATE INDEX group_heard_at ON group_heard(at);

CREATE TRIGGER group_heard_dirty_i AFTER INSERT ON group_heard
  WHEN NEW.origin = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id')
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('heard:' || (SELECT addr FROM users WHERE id = NEW.user_id) || ' ' || NEW.origin)
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER group_heard_dirty_u AFTER UPDATE ON group_heard
  WHEN NEW.origin = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id')
   AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('heard:' || (SELECT addr FROM users WHERE id = NEW.user_id) || ' ' || NEW.origin)
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
