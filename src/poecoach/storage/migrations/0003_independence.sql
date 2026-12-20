-- 0003: independence (plan §1.1). Additive only; gear_overrides is kept (read-only from I5, dropped later).

ALTER TABLE characters ADD COLUMN ascendancy TEXT;           -- from the level line
ALTER TABLE characters ADD COLUMN class_internal_id INTEGER; -- tree classes[].integerId

-- Full tree per revision (immutable rows; newest = current).
CREATE TABLE tree_revisions (
    id            INTEGER PRIMARY KEY,
    character_id  INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    source        TEXT NOT NULL CHECK (source IN ('pob', 'editor', 'log', 'guide')),
    tree_version  TEXT NOT NULL,
    ascendancy    TEXT,                          -- internalId, e.g. 'Witch3'
    nodes         TEXT NOT NULL,                 -- JSON [int]
    weapon_sets   TEXT NOT NULL DEFAULT '{}',    -- JSON {"<node>": 1|2|0}; 0 = pool, set not known
    attributes    TEXT NOT NULL DEFAULT '{}',    -- JSON {"<node>": "str"|"dex"|"int"}
    jewels        TEXT NOT NULL DEFAULT '{}',    -- JSON {"<socket node>": captured_gear.id}
    log_event_id  INTEGER,                       -- last log_events.id folded in
    created_at    TEXT NOT NULL
);
CREATE INDEX idx_tree_rev_char ON tree_revisions(character_id, id);

-- Gear per character (not per snapshot), so capture works with no PoB build.
CREATE TABLE captured_gear (
    id           INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    slot         TEXT NOT NULL,                  -- PoB slot name, or 'Jewel:<n>'
    raw          TEXT NOT NULL,
    item_hash    TEXT NOT NULL,
    ts           TEXT NOT NULL,
    UNIQUE (character_id, slot)
);

CREATE TABLE quest_choices (
    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    quest_key    TEXT NOT NULL,                  -- only keys from data/quests.json
    value        TEXT NOT NULL,                  -- 'done' | 'not_done' | the option text
    source       TEXT NOT NULL CHECK (source IN ('auto', 'user', 'pob')),
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (character_id, quest_key)
);

CREATE TABLE calibrations (
    id           INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    ts           TEXT NOT NULL,
    level        INTEGER,
    readings     TEXT NOT NULL,                  -- JSON {"life":1120,...}
    computed     TEXT NOT NULL,                  -- JSON, same keys, from the engine
    build_sha    TEXT NOT NULL                   -- sha256 of the composed XML
);
CREATE INDEX idx_calibrations_char ON calibrations(character_id, id);

-- Carry Ctrl+C overrides over (snapshot -> character). Oldest first, so when a character has
-- several snapshots with the same slot the newest override wins.
INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts)
SELECT s.character_id, g.slot, g.raw, g.item_hash, g.ts
FROM gear_overrides g JOIN snapshots s ON s.id = g.snapshot_id
WHERE s.character_id IS NOT NULL
ORDER BY g.ts, g.id
ON CONFLICT (character_id, slot) DO UPDATE
SET raw = excluded.raw, item_hash = excluded.item_hash, ts = excluded.ts;
