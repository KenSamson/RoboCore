-- State DB v22: group settings (backlog B3 F3; spec 23.1 decision 3).
-- Some settings are the group's, not one bot's (groupsettings.py lists
-- them): the STATREP questions and settings, profile fields, room
-- defaults, ... A change to them, however it's made (a command, the
-- web, set_config.py, sqlite by hand), is marked in setting_dirty by
-- the triggers below; the listener shares it with the group and keeps
-- when and where it was last changed in setting_versions ("last change
-- wins", (at, origin) compared). Changes that came from a peer are
-- written with updated_by 'peer:...' (config) or unmarked afterwards.
-- (An upsert, not INSERT OR REPLACE: inside a trigger the outer
-- statement's conflict handling would override OR REPLACE.)
CREATE TABLE setting_versions (
    key     TEXT PRIMARY KEY,          -- config:<topic>.<field>, statrep_fields:<field>, profile_fields:<field>
    at      INTEGER NOT NULL,
    origin  TEXT    NOT NULL
) WITHOUT ROWID;

CREATE TABLE setting_dirty (
    key  TEXT PRIMARY KEY,
    at   INTEGER NOT NULL DEFAULT (unixepoch())
) WITHOUT ROWID;

CREATE TRIGGER config_dirty_i AFTER INSERT ON config
  WHEN NEW.updated_by IS NOT 'seed' AND COALESCE(NEW.updated_by, '') NOT LIKE 'peer:%' BEGIN
  INSERT INTO setting_dirty (key) VALUES ('config:' || lower(NEW.topic) || '.' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER config_dirty_u AFTER UPDATE ON config
  WHEN NEW.updated_by IS NOT 'seed' AND COALESCE(NEW.updated_by, '') NOT LIKE 'peer:%'
   AND (NEW.value IS NOT OLD.value) BEGIN
  INSERT INTO setting_dirty (key) VALUES ('config:' || lower(NEW.topic) || '.' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER config_dirty_d AFTER DELETE ON config BEGIN
  INSERT INTO setting_dirty (key) VALUES ('config:' || lower(OLD.topic) || '.' || lower(OLD.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statrep_fields_dirty_i AFTER INSERT ON statrep_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_fields:' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statrep_fields_dirty_u AFTER UPDATE ON statrep_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_fields:' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER statrep_fields_dirty_d AFTER DELETE ON statrep_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('statrep_fields:' || lower(OLD.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER profile_fields_dirty_i AFTER INSERT ON profile_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('profile_fields:' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER profile_fields_dirty_u AFTER UPDATE ON profile_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('profile_fields:' || lower(NEW.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER profile_fields_dirty_d AFTER DELETE ON profile_fields BEGIN
  INSERT INTO setting_dirty (key) VALUES ('profile_fields:' || lower(OLD.field))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
