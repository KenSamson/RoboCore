-- Log DB v3 (W6a, spec 22.9a): counters for the web's charts, and the
-- command word on every command event.
--
-- 1. info.cmd on older command events (kind cmd, and lxmf in), worked out
--    from the text the way listener.cmd_name() does: the command word,
--    post (>room), relay (@name), (text) for anything else, (empty).
--    The word list is the listener's commands as of 2026-12-10. Events whose
--    text wasn't logged ([logging] dms no) stay without one.
CREATE TEMP TABLE v3_words (w TEXT PRIMARY KEY);
INSERT INTO v3_words (w) VALUES ('addchan'), ('advert'), ('allow'), ('ban'), ('bans'), ('block'), ('channels'), ('chanpw'), ('clear'), ('contacts'), ('days'), ('delchan'), ('deny'), ('describe'), ('fields'), ('forget'), ('help'), ('info'), ('join'), ('kick'), ('last'), ('leave'), ('me'), ('member'), ('members'), ('mute'), ('ok'), ('peer'), ('peers'), ('perms'), ('ping'), ('post'), ('queue'), ('radd'), ('rdel'), ('re'), ('reboot'), ('receipts'), ('relay'), ('rooms'), ('rpw'), ('rset'), ('set'), ('setinfo'), ('share'), ('st'), ('statrep'), ('statreps'), ('status'), ('stop'), ('tag'), ('tags'), ('temp'), ('unban'), ('unpark'), ('untag'), ('use'), ('user'), ('users'), ('verify'), ('vis'), ('where'), ('who'), ('whois');
UPDATE events SET info = json_set(CASE WHEN json_valid(info) THEN info ELSE '{}' END, '$.cmd', CASE WHEN text IS NULL OR trim(text) = '' THEN '(empty)'
                 WHEN substr(trim(text), 1, 1) = '>' AND length(trim(text)) > 1 THEN 'post'
                 WHEN substr(trim(text), 1, 1) = '@' AND length(trim(text)) > 1 THEN 'relay'
                 WHEN lower(substr(trim(text), 1, CASE WHEN instr(trim(text), ' ') > 0 THEN instr(trim(text), ' ') - 1 ELSE length(trim(text)) END)) IN (SELECT w FROM v3_words) THEN lower(substr(trim(text), 1, CASE WHEN instr(trim(text), ' ') > 0 THEN instr(trim(text), ' ') - 1 ELSE length(trim(text)) END))
                 ELSE '(text)' END)
    WHERE (kind = 'cmd' OR (kind = 'lxmf' AND direction = 'in'))
      AND text IS NOT NULL AND json_extract(CASE WHEN json_valid(info) THEN info ELSE '{}' END, '$.cmd') IS NULL;
DROP TABLE v3_words;

-- 2. stats_daily: counts only, no text. Every event adds 1 to its day,
--    kind, direction, transport and name (the channel, room, command or
--    delivery result); a summary event adds its n. Unlogged channels with
--    [logging] unlogged = skip and LXMF commands are counted directly.
--    Kept forever (a few hundred rows a year).
CREATE TABLE stats_daily (
    day        TEXT NOT NULL,              -- local date, YYYY-MM-DD
    kind       TEXT NOT NULL,
    direction  TEXT NOT NULL,
    transport  TEXT NOT NULL DEFAULT '',
    name       TEXT NOT NULL DEFAULT '',
    n          INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, kind, direction, transport, name)
) WITHOUT ROWID;
CREATE INDEX stats_daily_kind ON stats_daily(kind, day);

-- what's already in the log, counted once so the charts start with history
INSERT INTO stats_daily (day, kind, direction, transport, name, n)
    SELECT date(ts, 'unixepoch', 'localtime'), kind, direction, COALESCE(transport, ''),
           COALESCE(channel, room, json_extract(info, '$.cmd'), ''), count(*)
    FROM events WHERE NOT (kind = 'lxmf' AND direction = 'in') OR info IS NULL OR NOT json_valid(info)
       OR json_extract(info, '$.cmd') IS NULL
    GROUP BY 1, 2, 3, 4, 5
    ON CONFLICT DO NOTHING;
-- LXMF messages in: as an lxmf event (no name) and as a cmd over lxmf,
-- the same as the listener counts them now
INSERT INTO stats_daily (day, kind, direction, transport, name, n)
    SELECT date(ts, 'unixepoch', 'localtime'), 'lxmf', 'in', 'lxmf', '', count(*)
    FROM events WHERE kind = 'lxmf' AND direction = 'in' AND json_valid(info) AND json_extract(info, '$.cmd') IS NOT NULL
    GROUP BY 1 ON CONFLICT DO UPDATE SET n = n + excluded.n;
INSERT INTO stats_daily (day, kind, direction, transport, name, n)
    SELECT date(ts, 'unixepoch', 'localtime'), 'cmd', 'in', 'lxmf', json_extract(info, '$.cmd'), count(*)
    FROM events WHERE kind = 'lxmf' AND direction = 'in' AND json_valid(info) AND json_extract(info, '$.cmd') IS NOT NULL
    GROUP BY 1, 5 ON CONFLICT DO UPDATE SET n = n + excluded.n;
