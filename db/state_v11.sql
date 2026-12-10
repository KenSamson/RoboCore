-- State DB v11: location is sensitive in an emergency (owner, 2026-12-10).
-- The grid square becomes private by default, like the street address,
-- what3words and lat/long already are. Only the default changes: values
-- people already set keep the visibility they chose (vis FIELD ...).
UPDATE profile_fields SET default_vis = 'private' WHERE field = 'grid';
