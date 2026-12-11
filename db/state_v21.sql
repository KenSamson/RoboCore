-- State DB v21: people group-wide (backlog B3 F2; spec 23.4).
-- One row per person and field that the group shares (role, name,
-- alias, share, receipts, gowner, tag:<tag>): when and by which bot it
-- was last changed. "Last change wins" compares (at, origin).
CREATE TABLE person_versions (
    addr    TEXT    NOT NULL,          -- users.addr: MeshCore key or lxmf:<address>
    field   TEXT    NOT NULL,
    at      INTEGER NOT NULL,
    origin  TEXT    NOT NULL,
    PRIMARY KEY (addr, field)
) WITHOUT ROWID;

-- A group owner: an owner on every bot in the group (only a group owner
-- names another; the first by a Pi owner while there are none).
ALTER TABLE users ADD COLUMN group_owner INTEGER NOT NULL DEFAULT 0 CHECK (group_owner IN (0, 1));
