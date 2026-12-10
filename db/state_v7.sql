-- State DB v7: the LXMF bridge. lxmf_bot.py (Reticulum side) and the
-- listener (command handler) talk through this table.
--   dir 'in'   a message from an LXMF address; lxmf_bot adds it ('new'), the
--              listener takes it ('taken') and answers ('done'); if nobody
--              takes it within [lxmf] answer_s, lxmf_bot marks it 'timeout'
--              and says the commands are offline
--   dir 'out'  an answer; the listener adds it ('new'), lxmf_bot sends it
--              ('sending') and records how it went ('delivered' = on the
--              phone, 'node' = left at the propagation node, 'failed')
CREATE TABLE lxmf_queue (
    id         INTEGER PRIMARY KEY,
    dir        TEXT NOT NULL CHECK (dir IN ('in', 'out')),
    peer       TEXT NOT NULL,            -- LXMF address, 32 hex
    peer_name  TEXT,                     -- display name from their announce, if known
    text       TEXT NOT NULL,
    lxmf_id    TEXT UNIQUE,              -- in: the LXMF message hash (duplicates ignored)
    reply_to   INTEGER REFERENCES lxmf_queue(id) ON DELETE SET NULL,
    state      TEXT NOT NULL DEFAULT 'new'
               CHECK (state IN ('new', 'taken', 'done', 'timeout',
                                'sending', 'delivered', 'node', 'failed')),
    created    INTEGER NOT NULL DEFAULT (unixepoch()),
    updated    INTEGER
);
CREATE INDEX lxmf_queue_work ON lxmf_queue(dir, state, id);
CREATE INDEX lxmf_queue_created ON lxmf_queue(created);
