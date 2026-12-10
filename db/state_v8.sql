-- State DB v8: the delivery engine sends over LXMF too.
--   users.addr          where to send: the MeshCore key (64 hex), or
--                       'lxmf:' + the LXMF address for LXMF people.
--                       Computed (VIRTUAL), never written.
--   deliveries.lxmf_row the lxmf_queue 'out' row carrying an LXMF delivery
--                       (several playback parts can share one row)
ALTER TABLE users ADD COLUMN addr TEXT
    GENERATED ALWAYS AS (COALESCE(pubkey, 'lxmf:' || lxmf_hash)) VIRTUAL;
CREATE INDEX users_addr ON users(addr);
ALTER TABLE deliveries ADD COLUMN lxmf_row INTEGER;
CREATE INDEX deliveries_lxmf_row ON deliveries(lxmf_row) WHERE lxmf_row IS NOT NULL;
CREATE INDEX deliveries_transport_state ON deliveries(transport, state);
