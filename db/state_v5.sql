-- State DB v5: late-delivery prefix.
--   deliveries.prefix  the "12/9 2:25p " put in front of a message that went
--                      out late (decided at each first send, reused by its
--                      retries so every attempt carries the same text)
ALTER TABLE deliveries ADD COLUMN prefix TEXT;
