-- State DB v28: the landing page and news (spec 25, owner 2026-12-11).
-- One table for what the owners write for everyone:
--   kind 'post'   a news post (gid random); pinned, expires, members only
--   kind 'page'   an info page (gid 'page:<slug>'): frequencies, nets, ...
--   kind 'intro'  the landing page's introduction (gid 'intro', one row)
-- Group-wide like profiles (spec 23): every change is marked in
-- setting_dirty as news:<gid>; news.py shares it through the group layer
-- (last change wins); a delete travels too.
CREATE TABLE news (
    gid          TEXT PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('post', 'page', 'intro')),
    slug         TEXT,                               -- pages: the address /info/<slug>
    title        TEXT NOT NULL DEFAULT '',
    body         TEXT NOT NULL DEFAULT '',
    pinned       INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    members_only INTEGER NOT NULL DEFAULT 0 CHECK (members_only IN (0, 1)),
    expires_at   INTEGER,                            -- posts: leaves the landing page then
    sort         INTEGER NOT NULL DEFAULT 100,       -- pages: their order
    posted_by    TEXT,
    posted_at    INTEGER NOT NULL DEFAULT (unixepoch()),
    edited_at    INTEGER
) WITHOUT ROWID;
CREATE INDEX news_kind ON news(kind, posted_at);

CREATE TRIGGER news_dirty_i AFTER INSERT ON news BEGIN
  INSERT INTO setting_dirty (key) VALUES ('news:' || NEW.gid) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER news_dirty_u AFTER UPDATE ON news BEGIN
  INSERT INTO setting_dirty (key) VALUES ('news:' || NEW.gid) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER news_dirty_d AFTER DELETE ON news BEGIN
  INSERT INTO setting_dirty (key) VALUES ('news:' || OLD.gid) ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
