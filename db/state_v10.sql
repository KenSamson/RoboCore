-- State DB v10: profiles and STATREP (spec §22, W1). Field lists approved by
-- the owner 2026-12-10.
--   profile_fields    what each profile field is (label, type, limits, default
--                     visibility, settable over the mesh or web only)
--   statrep_fields    the STATREP questions (wording, order, answers)
--   statreps          one row per report: overall + status_text required, the
--                     rest optional (NULL = not answered); never changed after
--                     the conversation/form that made it ends
--   statrep_sessions  mesh STATREP conversations in progress
--   user_tags         groups of people (first tag: statrep = sees full STATREPs)
--   statrep_expect    who is expected to report; when they were last reminded

CREATE TABLE profile_fields (
    field       TEXT PRIMARY KEY COLLATE NOCASE,
    label       TEXT NOT NULL,
    help        TEXT NOT NULL DEFAULT '',
    type        TEXT NOT NULL DEFAULT 'text'
                CHECK (type IN ('text', 'choice', 'multi', 'number', 'phone', 'email', 'grid', 'yesno', 'date')),
    choices     TEXT NOT NULL DEFAULT '',          -- comma-separated, for choice/multi
    max_len     INTEGER NOT NULL DEFAULT 60,
    default_vis TEXT NOT NULL DEFAULT 'local' CHECK (default_vis IN ('private', 'local', 'shared')),
    required    INTEGER NOT NULL DEFAULT 0 CHECK (required IN (0, 1)),
    grp         TEXT NOT NULL DEFAULT 'Other',
    sort        INTEGER NOT NULL DEFAULT 900,
    mesh        INTEGER NOT NULL DEFAULT 1 CHECK (mesh IN (0, 1)),   -- settable over the mesh
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
) WITHOUT ROWID;

INSERT INTO profile_fields (field, label, help, type, choices, max_len, default_vis, grp, sort, mesh) VALUES
('name',          'Name or handle',            '',                                   'text',   '', 40, 'local',   'Identity', 10, 1),
('call',          'Callsign',                  'e.g. KA0XXX',                        'text',   '', 10, 'local',   'Identity', 20, 1),
('first',         'First name',                '',                                   'text',   '', 30, 'local',   'Identity', 30, 1),
('last',          'Last name',                 '',                                   'text',   '', 30, 'private', 'Identity', 40, 1),
('tactical',      'Tactical call',             'e.g. Shelter 2',                     'text',   '', 20, 'local',   'Identity', 50, 1),
('license',       'License class',             '',                                   'choice', 'none,Tech,General,Advanced,Extra,GMRS,other', 20, 'local', 'Identity', 60, 1),
('phone',         'Phone',                     '',                                   'phone',  '', 30, 'private', 'Contact', 110, 0),
('email',         'Email',                     '',                                   'email',  '', 80, 'private', 'Contact', 120, 0),
('alt_contact',   'Other way to reach me',     'e.g. Winlink KA0XXX',                'text',   '', 60, 'private', 'Contact', 130, 1),
('loc',           'Town or area',              'not an exact location',              'text',   '', 60, 'local',   'Location', 210, 1),
('county',        'County',                    '',                                   'text',   '', 30, 'local',   'Location', 220, 1),
('grid',          'Grid square',               '4 or 6 characters, e.g. EM28',       'grid',   '', 6,  'local',   'Location', 230, 1),
('address',       'Street address',            'for welfare checks; optional',       'text',   '', 80, 'private', 'Location', 240, 0),
('w3w',           'what3words address',        'e.g. ///filled.count.soap',          'text',   '', 60, 'private', 'Location', 250, 1),
('latlon',        'Latitude, longitude',       'e.g. 39.0, -95.2',                   'text',   '', 40, 'private', 'Location', 260, 1),
('gear',          'Radio / node / antenna',    '',                                   'text',   '', 60, 'local',   'Radio and power', 310, 1),
('bands',         'Bands and modes',           'pick several, comma-separated',      'multi',  'HF,6m,2m,70cm,GMRS,FRS,MeshCore,Meshtastic,Reticulum,Winlink,APRS', 100, 'local', 'Radio and power', 320, 1),
('backup_power',  'Backup power',              'pick several, comma-separated',      'multi',  'none,battery,solar,generator,vehicle', 60, 'local', 'Radio and power', 330, 1),
('power_hours',   'Hours without grid power',  'a number',                           'number', '', 6,  'local',   'Radio and power', 340, 1),
('groups',        'Groups',                    'pick several, comma-separated',      'multi',  'ARES,RACES,CERT,Skywarn,club,other', 60, 'local', 'Skills and groups', 410, 1),
('skills',        'Skills',                    'pick several, comma-separated',      'multi',  'first aid,CPR,EMT/medic,nurse/doctor,net control,digital modes,mechanic,electrician,chainsaw,languages,other', 150, 'local', 'Skills and groups', 420, 1),
('languages',     'Languages',                 '',                                   'text',   '', 40, 'local',   'Skills and groups', 430, 1),
('household',     'People in household',       'a number',                           'number', '', 3,  'private', 'Household', 510, 1),
('pets',          'Pets',                      '',                                   'text',   '', 40, 'private', 'Household', 520, 1),
('medical_needs', 'Medical or mobility needs', 'e.g. power-dependent equipment',     'text',   '', 80, 'private', 'Household', 530, 0),
('emerg_contact', 'Emergency contact',         'name and phone',                     'text',   '', 80, 'private', 'Household', 540, 0),
('note',          'Anything else',             '',                                   'text',   '', 60, 'local',   'Other', 610, 1);

-- fields an owner added to [user-fields] before v10 carry on as plain text
INSERT INTO profile_fields (field, label, sort)
    SELECT lower(field), COALESCE(NULLIF(value, ''), field), 800 FROM config
    WHERE topic = 'user-fields'
    ON CONFLICT(field) DO NOTHING;

CREATE TABLE statrep_fields (
    field     TEXT PRIMARY KEY COLLATE NOCASE,
    label     TEXT NOT NULL,                       -- short, for views and the web
    ask       TEXT NOT NULL,                       -- the mesh question (<= 110 bytes)
    type      TEXT NOT NULL CHECK (type IN ('gyr', 'choice', 'text', 'number', 'yesno')),
    choices   TEXT NOT NULL DEFAULT '',            -- gyr: "G=..|Y=..|R=.."; choice: "a,b,c"
    max_len   INTEGER NOT NULL DEFAULT 100,
    required  INTEGER NOT NULL DEFAULT 0 CHECK (required IN (0, 1)),
    sort      INTEGER NOT NULL,
    mesh      INTEGER NOT NULL DEFAULT 1 CHECK (mesh IN (0, 1)),
    web       INTEGER NOT NULL DEFAULT 1 CHECK (web IN (0, 1)),
    active    INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
) WITHOUT ROWID;

INSERT INTO statrep_fields (field, label, ask, type, choices, max_len, required, sort) VALUES
('overall',     'Overall',    'Overall, how are you?',          'gyr',    'G=all OK|Y=problems|R=need help', 1, 1, 10),
('status_text', 'Status',     'In a few words?',                'text',   '', 60, 1, 20),
('people',      'Household',  'Everyone in the household OK?',  'gyr',    'G=all OK|Y=minor injury/illness|R=hurt/missing', 1, 0, 30),
('power',       'Power',      'Grid power?',                    'gyr',    'G=on|Y=out, on backup|R=out, no backup', 1, 0, 40),
('water',       'Water',      'Water?',                         'gyr',    'G=normal|Y=boil order/stored|R=none', 1, 0, 50),
('food',        'Food',       'Food and supplies?',             'gyr',    'G=7+ days|Y=2-7 days|R=under 2 days', 1, 0, 60),
('shelter',     'Home',       'Your home?',                     'gyr',    'G=no damage|Y=damaged, livable|R=not livable', 1, 0, 70),
('phone',       'Phone',      'Phone / cell service?',          'gyr',    'G=working|Y=patchy|R=down', 1, 0, 80),
('internet',    'Internet',   'Internet?',                      'gyr',    'G=working|Y=patchy|R=down', 1, 0, 90),
('roads',       'Roads',      'Roads near you?',                'gyr',    'G=passable|Y=slow/some blocked|R=impassable', 1, 0, 100),
('fuel',        'Fuel',       'Fuel (vehicle, generator)?',     'gyr',    'G=enough|Y=low|R=none', 1, 0, 110),
('medical',     'Medical',    'Medical needs met?',             'gyr',    'G=yes|Y=concern soon|R=urgent', 1, 0, 120),
('needs',       'Needs',      'Anything you need? (or none)',   'text',   '', 100, 0, 130),
('can_help',    'Can help',   'Can you help others?',           'choice', 'no,local,area,radio relay', 20, 0, 140),
('note',        'Note',       'Anything else? (or none)',       'text',   '', 100, 0, 150);

CREATE TABLE statreps (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    via         TEXT NOT NULL CHECK (via IN ('mesh', 'lxmf', 'web', 'owner')),
    entered_by  TEXT,                              -- who typed it in, if not the person
    loc         TEXT,                              -- their profile loc/grid/latlon at the time
    grid        TEXT,
    latlon      TEXT,
    overall     TEXT NOT NULL CHECK (overall IN ('G', 'Y', 'R')),
    status_text TEXT NOT NULL,
    people      TEXT CHECK (people   IN ('G', 'Y', 'R')),
    power       TEXT CHECK (power    IN ('G', 'Y', 'R')),
    water       TEXT CHECK (water    IN ('G', 'Y', 'R')),
    food        TEXT CHECK (food     IN ('G', 'Y', 'R')),
    shelter     TEXT CHECK (shelter  IN ('G', 'Y', 'R')),
    phone       TEXT CHECK (phone    IN ('G', 'Y', 'R')),
    internet    TEXT CHECK (internet IN ('G', 'Y', 'R')),
    roads       TEXT CHECK (roads    IN ('G', 'Y', 'R')),
    fuel        TEXT CHECK (fuel     IN ('G', 'Y', 'R')),
    medical     TEXT CHECK (medical  IN ('G', 'Y', 'R')),
    needs       TEXT,
    can_help    TEXT,
    note        TEXT
);
CREATE INDEX statreps_user ON statreps(user_id, created_at);
CREATE INDEX statreps_time ON statreps(created_at);

CREATE TABLE statrep_sessions (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    statrep_id  INTEGER REFERENCES statreps(id) ON DELETE CASCADE,  -- NULL until the required two are in
    step        INTEGER NOT NULL DEFAULT 0,        -- index into the active mesh questions
    draft       TEXT NOT NULL DEFAULT '{}',        -- answers before the report is saved (JSON)
    via         TEXT NOT NULL DEFAULT 'mesh',
    started_at  INTEGER NOT NULL DEFAULT (unixepoch()),
    last_at     INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE TABLE user_tags (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tag      TEXT NOT NULL COLLATE NOCASE,
    set_by   TEXT,
    set_at   INTEGER NOT NULL DEFAULT (unixepoch()),
    PRIMARY KEY (user_id, tag)
) WITHOUT ROWID;
CREATE INDEX user_tags_tag ON user_tags(tag);

CREATE TABLE statrep_expect (
    user_id           INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    expected          INTEGER NOT NULL DEFAULT 1 CHECK (expected IN (0, 1)),
    last_reminded_at  INTEGER
);
