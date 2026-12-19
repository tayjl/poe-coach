-- 0001: initial schema. schema_version is written by storage.db.migrate().

CREATE TABLE settings (
    key  TEXT PRIMARY KEY,
    json TEXT NOT NULL
);

CREATE TABLE consents (
    key        TEXT PRIMARY KEY,
    granted    INTEGER NOT NULL CHECK (granted IN (0, 1)),
    updated_at TEXT NOT NULL
);

CREATE TABLE characters (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL UNIQUE,
    class     TEXT,
    level     INTEGER,
    league    TEXT,
    last_seen TEXT
);

-- (source, file_gen, file_offset) is unique: file_gen is Tailer.file_gen and changes when
-- Client.txt is truncated/rotated, so offsets restarting at 0 do not collide. Not per character:
-- events can precede character detection, and NULLs never collide in UNIQUE.
CREATE TABLE log_events (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    character_id INTEGER REFERENCES characters(id) ON DELETE SET NULL,
    kind         TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    source       TEXT NOT NULL DEFAULT 'Client.txt',
    file_gen     TEXT NOT NULL DEFAULT '',
    file_offset  INTEGER NOT NULL,
    UNIQUE (source, file_gen, file_offset)
);
CREATE INDEX idx_log_events_char_ts ON log_events(character_id, ts);
CREATE INDEX idx_log_events_kind_ts ON log_events(kind, ts);

CREATE TABLE zones (
    area_id TEXT PRIMARY KEY,
    name    TEXT NOT NULL,
    act     INTEGER
);

CREATE TABLE guides (
    id     INTEGER PRIMARY KEY,
    family TEXT NOT NULL,
    path   TEXT NOT NULL UNIQUE,
    sha256 TEXT NOT NULL,
    author TEXT,
    link   TEXT
);

CREATE TABLE guide_stages (
    id       INTEGER PRIMARY KEY,
    guide_id INTEGER NOT NULL REFERENCES guides(id) ON DELETE CASCADE,
    ordinal  INTEGER NOT NULL,
    label    TEXT NOT NULL,
    act_from INTEGER,
    act_to   INTEGER,
    lvl_min  INTEGER,
    lvl_max  INTEGER,
    UNIQUE (guide_id, ordinal)
);

CREATE TABLE stage_passives (
    id       INTEGER PRIMARY KEY,
    stage_id INTEGER NOT NULL REFERENCES guide_stages(id) ON DELETE CASCADE,
    node     TEXT NOT NULL,
    UNIQUE (stage_id, node)
);

CREATE TABLE stage_skills (
    id       INTEGER PRIMARY KEY,
    stage_id INTEGER NOT NULL REFERENCES guide_stages(id) ON DELETE CASCADE,
    skill    TEXT NOT NULL,
    supports TEXT NOT NULL DEFAULT '[]',
    UNIQUE (stage_id, skill)
);

CREATE TABLE stage_slots (
    id       INTEGER PRIMARY KEY,
    stage_id INTEGER NOT NULL REFERENCES guide_stages(id) ON DELETE CASCADE,
    slot     TEXT NOT NULL,
    UNIQUE (stage_id, slot)
);

CREATE TABLE stage_slot_priorities (
    id          INTEGER PRIMARY KEY,
    stage_slot_id INTEGER NOT NULL REFERENCES stage_slots(id) ON DELETE CASCADE,
    slot        TEXT NOT NULL,
    rank        INTEGER NOT NULL,
    text_raw    TEXT NOT NULL,
    stat_key    TEXT,
    weight      REAL,
    UNIQUE (stage_slot_id, rank)
);

CREATE TABLE engine_installs (
    id             INTEGER PRIMARY KEY,
    version        TEXT NOT NULL UNIQUE,
    path           TEXT NOT NULL,
    sha256         TEXT NOT NULL,
    runtime_sha256 TEXT,
    installed_at   TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    smoke_ok       INTEGER CHECK (smoke_ok IN (0, 1))
);
CREATE UNIQUE INDEX idx_engine_installs_one_active ON engine_installs(active) WHERE active = 1;

CREATE TABLE snapshots (
    id             INTEGER PRIMARY KEY,
    character_id   INTEGER REFERENCES characters(id) ON DELETE CASCADE,
    source         TEXT NOT NULL CHECK (source IN ('code', 'import', 'planner')),
    taken_at       TEXT NOT NULL,
    engine_version TEXT,
    xml            TEXT,
    stats_json     TEXT
);
CREATE INDEX idx_snapshots_char_taken ON snapshots(character_id, taken_at);

CREATE TABLE snapshot_items (
    id          INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    slot        TEXT NOT NULL,
    raw         TEXT NOT NULL,
    parsed_json TEXT,
    UNIQUE (snapshot_id, slot)
);

CREATE TABLE snapshot_passives (
    id          INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    node        TEXT NOT NULL,
    UNIQUE (snapshot_id, node)
);

CREATE TABLE snapshot_gems (
    id          INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    skill       TEXT NOT NULL,
    gem         TEXT NOT NULL,
    level       INTEGER,
    is_support  INTEGER NOT NULL DEFAULT 0 CHECK (is_support IN (0, 1))
);
CREATE INDEX idx_snapshot_gems_snapshot ON snapshot_gems(snapshot_id);

CREATE TABLE items_seen (
    id          INTEGER PRIMARY KEY,
    hash        TEXT NOT NULL UNIQUE,
    raw         TEXT NOT NULL,
    parsed_json TEXT,
    ts          TEXT NOT NULL
);

CREATE TABLE evaluations (
    id             INTEGER PRIMARY KEY,
    item_id        INTEGER NOT NULL REFERENCES items_seen(id) ON DELETE CASCADE,
    snapshot_id    INTEGER REFERENCES snapshots(id) ON DELETE SET NULL,
    slot           TEXT,
    method         TEXT NOT NULL CHECK (method IN ('rough', 'pob')),
    dps_pct        REAL,
    ehp_pct        REAL,
    res_json       TEXT,
    verdict        TEXT NOT NULL,
    reason         TEXT,
    engine_version TEXT
);
CREATE INDEX idx_evaluations_item ON evaluations(item_id);
CREATE INDEX idx_evaluations_snapshot ON evaluations(snapshot_id);

CREATE TABLE prices (
    source     TEXT NOT NULL,
    league     TEXT NOT NULL,
    category   TEXT NOT NULL,
    key        TEXT NOT NULL,
    value_ex   REAL NOT NULL,
    volume     REAL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, league, category, key)
) WITHOUT ROWID;

CREATE TABLE http_cache (
    url        TEXT PRIMARY KEY,
    etag       TEXT,
    fetched_at TEXT NOT NULL,
    status     INTEGER
);

CREATE TABLE trade_searches (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,
    query_hash TEXT NOT NULL,
    status     INTEGER,
    rate_state TEXT
);
CREATE INDEX idx_trade_searches_ts ON trade_searches(ts);

CREATE TABLE ai_threads (
    id         INTEGER PRIMARY KEY,
    title      TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE ai_messages (
    id        INTEGER PRIMARY KEY,
    thread_id INTEGER NOT NULL REFERENCES ai_threads(id) ON DELETE CASCADE,
    role      TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content   TEXT NOT NULL,
    ts        TEXT NOT NULL
);
CREATE INDEX idx_ai_messages_thread ON ai_messages(thread_id, id);
