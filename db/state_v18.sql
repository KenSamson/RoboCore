-- State DB v18: federation groups (owner's ask 2026-12-11; docs/backlog.md B1).
-- This bot's own group is [federation] group / group_id in config. Each
-- peer's group, as its HELLO said, is kept here; group_state is
-- 'ok' (same group id), 'none' (the peer has no group yet: it joins ours
-- on our HELLO) or 'refused' (another group: nothing shared but HELLO).
ALTER TABLE bots ADD COLUMN fed_group TEXT;
ALTER TABLE bots ADD COLUMN fed_group_id TEXT;
ALTER TABLE bots ADD COLUMN group_state TEXT CHECK (group_state IN ('ok', 'none', 'refused'));
