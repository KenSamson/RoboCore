-- State DB v24: STATREPs group-wide (backlog B3 F5; spec 23.4).
-- Each filed report gets a group id gid = <origin_id>:<local id> (kept
-- when it travels); a change to it (filed, answered further, moved to a
-- known person, deleted) is marked in setting_dirty as statrep:<gid> and
-- groupsettings.py shares the whole row (last change wins). Who's
-- expected to report (statrep_expect.expected) is marked as
-- statrep_expect:<addr>. The question flow (statrep_sessions) stays on
-- the bot being talked to; the reminder time stays per bot.
ALTER TABLE statreps ADD COLUMN gid TEXT;
UPDATE statreps SET gid = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id') || ':' || id
 WHERE gid IS NULL;
CREATE UNIQUE INDEX statreps_gid ON statreps(gid);

CREATE TRIGGER statreps_dirty_i AFTER INSERT ON statreps BEGIN
  UPDATE statreps SET gid = (SELECT value FROM config WHERE topic = 'federation' AND field = 'origin_id') || ':' || NEW.id
   WHERE id = NEW.id AND gid IS NULL;
  INSERT INTO setting_dirty (key) SELECT 'statrep:' || gid FROM statreps WHERE id = NEW.id AND gid IS NOT NULL
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statreps_dirty_u AFTER UPDATE ON statreps WHEN NEW.gid IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep:' || NEW.gid)
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statreps_dirty_d AFTER DELETE ON statreps WHEN OLD.gid IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep:' || OLD.gid)
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;

CREATE TRIGGER statrep_expect_dirty_i AFTER INSERT ON statrep_expect
  WHEN (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_expect:' || (SELECT addr FROM users WHERE id = NEW.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statrep_expect_dirty_u AFTER UPDATE OF expected ON statrep_expect
  WHEN NEW.expected IS NOT OLD.expected AND (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_expect:' || (SELECT addr FROM users WHERE id = NEW.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statrep_expect_dirty_d AFTER DELETE ON statrep_expect
  WHEN (SELECT addr FROM users WHERE id = OLD.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_expect:' || (SELECT addr FROM users WHERE id = OLD.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
