-- State DB v23: profiles group-wide (backlog B3 F4; spec 23.4).
-- A change to someone's profile (user_info: value and visibility per
-- field), however it's made, is marked in setting_dirty as
-- user_info:<addr> <field>; groupsettings.py shares it (last change
-- wins) like the group settings (v22). People without an address
-- (web-only, remote) aren't shared.
CREATE TRIGGER user_info_dirty_i AFTER INSERT ON user_info
  WHEN (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('user_info:' || (SELECT addr FROM users WHERE id = NEW.user_id) || ' ' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER user_info_dirty_u AFTER UPDATE ON user_info
  WHEN (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL
   AND (NEW.value IS NOT OLD.value OR NEW.visibility IS NOT OLD.visibility) BEGIN
  INSERT INTO setting_dirty (key) VALUES ('user_info:' || (SELECT addr FROM users WHERE id = NEW.user_id) || ' ' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER user_info_dirty_d AFTER DELETE ON user_info
  WHEN (SELECT addr FROM users WHERE id = OLD.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('user_info:' || (SELECT addr FROM users WHERE id = OLD.user_id) || ' ' || lower(OLD.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
