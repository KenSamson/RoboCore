-- State DB v26: web accounts group-wide (backlog B3 F7; spec 23.6).
-- A person's web account (username, password hash, state, lock, who
-- invited them, when the password was set) is marked in setting_dirty as
-- web_account:<addr>; groupweb.py shares it through the group layer, so
-- the same password works on every bot's pages and a lock or disable
-- reaches all of them. Per bot: wrong-password count, last login,
-- sessions, trusted browsers, one-time codes. The hash is only ever sent
-- over the bots' (encrypted) LXMF link; nothing logs it.
CREATE TRIGGER web_accounts_dirty_i AFTER INSERT ON web_accounts
  WHEN (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('web_account:' || (SELECT addr FROM users WHERE id = NEW.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER web_accounts_dirty_u AFTER UPDATE OF username, pw_hash, pw_set_at, state, locked_until, invited_by ON web_accounts
  WHEN (SELECT addr FROM users WHERE id = NEW.user_id) IS NOT NULL
   AND (NEW.username IS NOT OLD.username OR NEW.pw_hash IS NOT OLD.pw_hash OR NEW.state IS NOT OLD.state
        OR NEW.locked_until IS NOT OLD.locked_until OR NEW.invited_by IS NOT OLD.invited_by) BEGIN
  INSERT INTO setting_dirty (key) VALUES ('web_account:' || (SELECT addr FROM users WHERE id = NEW.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
CREATE TRIGGER web_accounts_dirty_d AFTER DELETE ON web_accounts
  WHEN (SELECT addr FROM users WHERE id = OLD.user_id) IS NOT NULL BEGIN
  INSERT INTO setting_dirty (key) VALUES ('web_account:' || (SELECT addr FROM users WHERE id = OLD.user_id))
    ON CONFLICT(key) DO UPDATE SET at = unixepoch();
END;
