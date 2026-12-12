-- Default settings.  INSERT OR IGNORE: running db_init.py again never
-- overwrites a value the owner has changed.  To change a setting:
--   UPDATE config SET value = 'no', updated_at = unixepoch(), updated_by = 'owner'
--    WHERE topic = 'channel:Public' AND field = 'logged';
-- To add one:
--   INSERT INTO config(topic, field, value, updated_by)
--   VALUES ('channel:#fam', 'description', 'Family channel', 'owner');

INSERT OR IGNORE INTO config (topic, field, value, note, updated_by) VALUES
-- [bot]
('bot', 'name',  'RoboCore-One', 'node name shown in replies', 'seed'),
('bot', 'tag',   '',             'short tag for federation (e.g. KC); empty until decided', 'seed'),
('bot', 'owner', 'RadioManAlpha','owner node name (identity is the key in users)', 'seed'),
('bot', 'allowed_senders', '0ef56ae89e98', 'owner key prefixes (12 hex, comma-separated): every command; * = anyone', 'seed'),
('bot', 'public_commands',   'info, help', 'DM commands anyone (guests) may use', 'seed'),
('bot', 'user_commands',     'ping, temp, status, where, channels, info, help, last, days, stop, me, fields, set, clear, vis, share, whois, forget, join, leave, verify, post, rooms, who, use, mute, relay, re, receipts', 'DM commands for people the owner allowed (allow NAME)', 'seed'),
('bot', 'welcome_on_allow',  'yes', 'DM a welcome to someone when they are allowed (yes/no)', 'seed'),
('bot', 'public_cooldown_s', '30',   'a non-allowed sender gets at most one answer per this many seconds', 'seed'),
('bot', 'report_to',       '0ef56ae89e98', 'key prefix that gets the status report and reboot notice', 'seed'),

-- [radio]
('radio', 'port',              '/dev/ttyACM0', 'serial port (a command-line argument overrides it)', 'seed'),
('radio', 'baud',              '115200', NULL, 'seed'),
('radio', 'reconnect_delay_s', '10',     'wait before reconnecting after the radio drops', 'seed'),
('radio', 'max_channels',      '40',     'upper bound when reading channel slots', 'seed'),

-- [adverts]
('adverts', 'every_h',     '12',  'flood advert interval (one also goes out at startup)', 'seed'),
('adverts', 'min_gap_s',   '300', 'advert command refuses if one went out sooner', 'seed'),
('adverts', 'ack_delay_s', '3',   'pause before a commanded advert so the ACK goes first', 'seed'),

-- [messages]
('messages', 'max_reply',    '150', 'replies are cut to this many characters', 'seed'),
('messages', 'max_chan_reply', '130', 'longest channel post by the bot (160 bytes includes the bot name)', 'seed'),
('messages', 'dup_window_s', '900', 'a resent DM (same sender, timestamp, text) within this is ignored', 'seed'),

-- [reboot]
('reboot', 'delay_s', '10', 'reboot command waits this long so the reply gets out', 'seed'),

-- [logging]
('logging', 'unlogged', 'meta', 'channels/rooms with logged=no: meta = record who/when without text, skip = record nothing', 'seed'),
('logging', 'dms',      'yes',  'log DM text to/from the bot and relayed DMs (yes/no)', 'seed'),
('logging', 'tsv',      'yes',  'also keep logs/messages.log (TSV) (yes/no)', 'seed'),

-- [delivery]  round-robin delivery engine
('delivery', 'tick_ms',          '1500', 'round-robin tick: one send to the next waiting recipient per tick', 'seed'),
('delivery', 'max_inflight',     '3',    'recipients with an unacknowledged message at once (one each)', 'seed'),
('delivery', 'retry_after_s',    '30',   'no ACK: resend on the same route after this', 'seed'),
('delivery', 'flood_after_s',    '30',   'still no ACK: reset path and flood after this much more', 'seed'),
('delivery', 'park_after_s',     '30',   'still no ACK after the flood resend: give up (noack) and park the recipient', 'seed'),
('delivery', 'park',             'yes',  'after noack, hold that person''s messages until they are heard again (no = drop the message, carry on)', 'seed'),
('delivery', 'stale_reply_s',    '900',  'parked command replies older than this are dropped instead of sent late', 'seed'),
('delivery', 'keep_done_h',      '48',   'finished deliveries stay in the queue tables this long (the log DB keeps everything)', 'seed'),
('delivery', 'late_after_s',     '300',  'a message first sent this long after it was queued gets its queue time in front ("12/9 2:25p "); 0 = never', 'seed'),
('delivery', 'ttl_days',         '7',    'undelivered messages expire after this', 'seed'),
('delivery', 'airtime_s_per_10min', '60', 'TX budget per radio (s per 10 min, 0 = none); over it only replies go', 'seed'),
('delivery', 'airtime_person_s_per_10min', '20', 'TX budget for what is sent to each person (s per 10 min, 0 = none); owner: airtime NAME <s>', 'seed'),
('delivery', 'expiry_notice', 'yes', 'tell the sender when a held relay or room post expires undelivered', 'seed'),
('bot', 'radio_down_alert_min', '10', 'tell LXMF owners when the radio has been gone this long (0 = never)', 'seed'),
('bot', 'clock_alert_min', '10', 'tell the owners when the clock has not been synced (NTP, needs the internet) this long (0 = never)', 'seed'),
('places', 'same_m', '100', 'a move of more than this many metres starts a new place', 'seed'),
('places', 'keep_days', '90', 'positions are deleted after this many days', 'seed'),
('places', 'units', 'km', 'distances in where and on the web: km or mi (spec 26)', 'seed'),
('places', 'share_min', '5', 'a newer position of someone who has not moved goes to the other bots at most this often (minutes); a move of more than same_m goes at once', 'seed'),
('federation', 'share_places', 'yes', 'positions go to peer bots with HEARD (and theirs are kept); per peer: peer places TAG on|off', 'seed'),

-- [playback]  'last' and 'days' commands
('playback', 'default_n',         '10', 'n when the command gives none', 'seed'),
('playback', 'max_messages',      '100', 'normal ceiling per request; more only when asked explicitly (last N / all), up to keep', 'seed'),
('playback', 'max_days',          '14', 'largest n for days', 'seed'),
('playback', 'per_user_per_hour', '4',  'requests per user per hour', 'seed'),

-- [users]
('users', 'info_max_len',       '60',    'longest value for a profile field', 'seed'),
('users', 'default_visibility', 'local', 'visibility of a newly set field: private/local/shared', 'seed'),
('users', 'open_signup',        'no',    'yes = anyone may use relays/rooms; no = owner adds people', 'seed'),

-- [user-fields]  profile fields people may set:  set <field> <value>
('user-fields', 'name',  'Name or handle',                     NULL, 'seed'),
('user-fields', 'call',  'Amateur radio callsign',             NULL, 'seed'),
('user-fields', 'loc',   'Town or area (not an exact location)', NULL, 'seed'),
('user-fields', 'gear',  'Radio / node / antenna',             NULL, 'seed'),
('user-fields', 'note',  'Anything else, short',               NULL, 'seed'),

-- [statrep]  STATREP: st / ok / statrep / statreps (spec 22.5a-22.6)
('statrep', 'guests',       'yes', 'yes = anyone, guests too, may send a STATREP and see the short form (st, ok, statrep, statreps)', 'seed'),
('statrep', 'current_days', '7',   'a report older than this drops out of the summary (shows as no report)', 'seed'),
('statrep', 'remind_h',     '24',  'how long a STATREP call (statrep call, owner) stays open; while open, anyone who DMs the bot without a report since the call gets one reminder', 'seed'),
('statrep', 'call_at',      '0',   'when the current STATREP call opened (unix time; 0 = none). Set by statrep call / statrep call off', 'seed'),
('statrep', 'timeout_min',  '30',  'a mesh STATREP conversation ends after this many minutes without an answer', 'seed'),

-- [web]  the web pages (robocore-web, spec 22.2-22.8)
('web', 'port',              '8080', 'robocore-web listens here (home network only); restart robocore-web after a change', 'seed'),
('web', 'url',               '',     'the address put in code DMs; empty = http://<this Pi>.local:<port>', 'seed'),
('web', 'signup',            'owners', 'who may make web accounts: owners (webinvite NAME); nobody signs themselves up', 'seed'),
('web', 'trust_days',        '30',   '"trust this browser": skip the mesh code (not the password) for this many days; 0 = never', 'seed'),
('web', 'admin_always_code', 'no',   'yes = owners always need the mesh code, even on a trusted browser', 'seed'),
('web', 'idle_h',            '12',   'a signed-in browser is signed out after this many hours without a page', 'seed'),
('web', 'https',             'no',   'yes = cookies only over HTTPS (set when Gunicorn has a certificate, spec 22.3)', 'seed'),
('web', 'lan_only',          'yes',  'refuse requests from outside private addresses (192.168/16, 10/8, 172.16/12, localhost)', 'seed'),

-- [channel:*]  defaults for every channel
('channel:*', 'description',     '(no description yet)', 'one line, shown by info', 'seed'),
('channel:*', 'keep',            '500',  'messages held for playback (unlogged: RAM ring of this size)', 'seed'),
('channel:*', 'logged',          'yes',  'yes = text kept forever in the log DB; no = see [logging] unlogged', 'seed'),
('channel:*', 'playback',        'auto', 'auto = anyone for public/hashtag, members for private; anyone; members; no', 'seed'),
('channel:*', 'join',            'auto', 'who may become a member: auto = open for public/hashtag, password if one is set, else owner adds; open; password; owner', 'seed'),
('channel:*', 'commands',        'yes',  'answer !info and !help posted in the channel (yes/no)', 'seed'),
('channel:*', 'info_cooldown_s', '300',  'at most one in-channel reply per this many seconds', 'seed'),

-- channels on RoboCore-One today
('channel:Public', 'description', 'MeshCore public channel (everyone)', NULL, 'seed'),
('channel:#test',  'description', 'Test channel',                      NULL, 'seed'),

-- [relay]  @name DMs through the bot
('relay', 'per_hour',    '100', 'most relays one person may send per hour; 0 = no limit (owners: never limited)', 'seed'),
('relay', 'held_notice', 'yes', 'tell the sender when the recipient is away (once per person per hour)', 'seed'),
('relay', 'max_parts',   '4',   'a relay too long for one MeshCore DM is split into at most this many parts', 'seed'),

-- [federation]  bot <-> bot over LXMF (federation.py, docs/federation-build.md)
('federation', 'tag',           '',   'this bot''s short name for peers (empty = last part of the hostname, e.g. One)', 'seed'),
('federation', 'heartbeat_min', '10', 'PING each peer this often; down after 3 missed', 'seed'),
('federation', 'log_keep_days', '30', 'group-wide changes kept this long for peers catching up (older: a full sync)', 'seed'),
('federation', 'sync_bytes_per_min', '20000', 'most bytes of changes sent to one peer per minute (catch-up pace)', 'seed'),
('federation', 'audit_hour', '4', 'each night at this hour (local) every pair of peers checks it holds the same group data, and repairs it', 'seed'),
('federation', 'audit_tell', '20', 'owners are told when an audit repairs more than this many records (or fails)', 'seed'),
('federation', 'audit_settle_s', '300', 'records newer than this are left out of an audit (still on their way)', 'seed'),
('federation', 'audit_timeout_min', '60', 'an audit not finished in this time counts as failed', 'seed'),
('federation', 'retry_min',     '5',  'resend queued messages to a peer this often while it is down', 'seed'),
('federation', 'ttl_days',      '7',  'drop messages to a peer that stays away this long', 'seed'),
('federation', 'near_h',        '24', 'a bot sends to someone over its radio only if it heard them within this many hours', 'seed'),

-- [contacts]  keeping room on the radio's contact list (contacts.py)
('contacts', 'free',     '10',  'slots kept empty so new people can be added; the least-needed contacts are dropped first', 'seed'),
('contacts', 'tidy_min', '10',  'how often (minutes) to check; 0 = never automatically', 'seed'),
('contacts', 'max_drop', '20',  'most contacts dropped in one go', 'seed'),
('contacts', 'readd',    'yes', 'put someone back on the radio when the bot needs to message them', 'seed'),
('contacts', 'add_new',  'yes', 'when the radio is full, make room for a new person who adverts', 'seed'),
('contacts', 'keep',     '',    'names or key prefixes never dropped (contacts keep NAME)', 'seed'),
('contacts', 'max',      '100', 'radio capacity if the radio does not say', 'seed'),

-- [room:*]  defaults for every bot-hosted room
('room:*', 'description', '(no description yet)', 'one line, shown by info', 'seed'),
('room:*', 'logged',      'yes',  'yes/no, as for channels', 'seed'),
('room:*', 'playback',    'members', 'members / no', 'seed'),
('room:*', 'ttl_days',    '15',   'undelivered posts expire after this', 'seed'),
('room:*', 'max_members', '32',   NULL, 'seed'),
('room:*', 'keep',        '500',  'posts held for catch-up and playback', 'seed'),
('room:*', 'catchup_max', '100',   'most posts sent to a member coming back; older ones on request', 'seed'),
('room:*', 'summary',     'held', 'tell the author how a post went: all / held (only when someone missed it) / no', 'seed'),
('room:*', 'max_parts',   '4',    'a post too long for one MeshCore DM becomes at most this many numbered posts', 'seed'),
('room:*', 'federate',    'no',   'yes = shared with peer bots (rset ROOM federate yes); rooms are local by default', 'seed');
