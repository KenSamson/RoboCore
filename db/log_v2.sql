-- Log DB v2: channel lookups are case-insensitive (`channel = ? COLLATE
-- NOCASE`), which can't use a case-sensitive index: at 1M events a rare
-- channel took ~420 ms (full scan) instead of ~0.2 ms.
DROP INDEX IF EXISTS events_channel_ts;
CREATE INDEX events_channel_ts ON events(channel COLLATE NOCASE, ts) WHERE channel IS NOT NULL;
