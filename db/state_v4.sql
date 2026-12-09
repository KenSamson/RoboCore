-- State DB v4: indexes found by a scale test (1M events, 100k deliveries,
-- 2000 users; see SESSION_NOTES 2026-12-09).
--   The delivery engine's every-tick query starts from queued deliveries
--   (few) instead of from all unparked users (many).
CREATE INDEX IF NOT EXISTS deliveries_state_recipient ON deliveries(state, recipient_id, priority);
--   Foreign keys without an index (a delete in the parent table would scan).
CREATE INDEX IF NOT EXISTS users_last_radio ON users(last_radio_id);
CREATE INDEX IF NOT EXISTS bans_lifted_by   ON bans(lifted_by);
