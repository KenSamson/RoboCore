-- State DB v3: what the delivery engine needs on top of v1/v2.
--   messages.log_kind     the kind written to the event log (reply, report,
--                         welcome, reboot-notice, ...); messages.kind stays
--                         the engine's class (reply/dm/system/...)
--   messages.recipient    label for logs (the name at queue time)
--   deliveries.ack_codes  every ACK code sent for this delivery, space-separated
--                         (an ACK to any attempt counts; survives a restart)
ALTER TABLE messages   ADD COLUMN log_kind TEXT;
ALTER TABLE deliveries ADD COLUMN ack_codes TEXT;

DROP VIEW IF EXISTS v_queue;
CREATE VIEW v_queue AS
SELECT d.id, COALESCE(u.alias, u.name, b.tag) AS recipient,
       COALESCE(m.log_kind, m.kind) AS kind, d.priority, d.state, d.attempts,
       d.route, u.parked AS person_parked,
       datetime(d.created_at, 'unixepoch', 'localtime') AS queued,
       datetime(d.next_try_at, 'unixepoch', 'localtime') AS next_try,
       substr(m.text, 1, 40) AS text
FROM deliveries d
JOIN messages m ON m.id = d.message_id
LEFT JOIN users u ON u.id = d.recipient_id
LEFT JOIN bots  b ON b.id = d.recipient_bot_id
WHERE d.state IN ('queued', 'inflight', 'held', 'parked');
