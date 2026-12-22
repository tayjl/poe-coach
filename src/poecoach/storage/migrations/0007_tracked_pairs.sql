-- 0007: saved character + build pairs. The user picks the active one; nothing is picked by recency.
-- Additive: no row is deleted or moved. The old mybuild.mode/file and guide.* settings rows stay unread.

-- One order for "which is newer" across captures and imports, independent of the clock. Until now an
-- import deleted the captures it replaced; from here a newer import only hides them.
ALTER TABLE captured_gear ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
ALTER TABLE snapshots ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;

WITH ranked AS (
    SELECT kind, id, ROW_NUMBER() OVER (ORDER BY at, kind, id) AS n FROM (
        SELECT 0 AS kind, id, taken_at AS at FROM snapshots
        UNION ALL SELECT 1, id, ts FROM captured_gear))
UPDATE snapshots SET seq = ranked.n FROM ranked WHERE ranked.kind = 0 AND ranked.id = snapshots.id;

-- Same ranking again: seq is not part of the ORDER BY, so both statements number alike.
WITH ranked AS (
    SELECT kind, id, ROW_NUMBER() OVER (ORDER BY at, kind, id) AS n FROM (
        SELECT 0 AS kind, id, taken_at AS at FROM snapshots
        UNION ALL SELECT 1, id, ts FROM captured_gear))
UPDATE captured_gear SET seq = ranked.n FROM ranked
WHERE ranked.kind = 1 AND ranked.id = captured_gear.id;

CREATE TABLE tracked_pairs (
    id                INTEGER PRIMARY KEY,
    name              TEXT NOT NULL COLLATE NOCASE UNIQUE,
    character_id      INTEGER NOT NULL REFERENCES characters(id) ON DELETE RESTRICT,
    build_kind        TEXT CHECK (build_kind IN ('save', 'code', 'planner')),  -- NULL = captured gear only
    build_path        TEXT,                                                    -- save | planner
    build_snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE RESTRICT,     -- last import (save | code)
    build_mtime_ns    INTEGER,                                                 -- the save's mtime at that import
    guide_kind        TEXT CHECK (guide_kind IN ('code', 'planner')),          -- NULL = the game's own .build
    guide_path        TEXT,                                                    -- planner
    guide_snapshot_id INTEGER REFERENCES snapshots(id) ON DELETE RESTRICT,     -- code; with NULL kind: fallback
    stage_pin         TEXT,                                                    -- JSON: a stage's ordinal or label
    active            INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    created_at        TEXT NOT NULL,
    CHECK (build_kind IS NOT 'code' OR (build_snapshot_id IS NOT NULL AND build_path IS NULL)),
    CHECK (build_kind IS NULL OR build_kind = 'code' OR build_path IS NOT NULL),
    CHECK (guide_kind IS NOT 'code' OR guide_snapshot_id IS NOT NULL),
    CHECK (guide_kind IS NOT 'planner' OR guide_path IS NOT NULL)
);
CREATE UNIQUE INDEX idx_tracked_pairs_one_active ON tracked_pairs(active) WHERE active = 1;
CREATE INDEX idx_tracked_pairs_character ON tracked_pairs(character_id);

-- A pair is made here only when there is nothing to choose: the app has seen exactly one character
-- and knows it is the user's own. Everyone else picks (own = 0 does not mean "not mine", see 0006).
INSERT INTO tracked_pairs (name, character_id, build_kind, build_path, build_snapshot_id,
                           build_mtime_ns, guide_kind, guide_snapshot_id, stage_pin, active, created_at)
SELECT c.name, c.id,
       CASE WHEN m.id IS NULL THEN CASE WHEN f.path IS NOT NULL THEN 'save' END
            WHEN m.origin_path IS NULL THEN 'code' ELSE 'save' END,
       CASE WHEN m.id IS NULL THEN f.path ELSE m.origin_path END,
       m.id, m.origin_mtime_ns,
       CASE WHEN g.id IS NOT NULL AND EXISTS (
                SELECT 1 FROM settings WHERE key = 'guide.pinned' AND json = 'true') THEN 'code' END,
       g.id,
       (SELECT json FROM settings WHERE key = 'guide.stage_pin' AND json_type(json) IN ('integer', 'text')),
       1, strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')
FROM characters c
LEFT JOIN snapshots m ON m.id = (SELECT MAX(id) FROM snapshots WHERE role = 'mine')
LEFT JOIN (SELECT json_extract(json, '$') AS path FROM settings WHERE key = 'mybuild.file'
             AND json_type(json) = 'text'
             AND (SELECT json FROM settings WHERE key = 'mybuild.mode') = '"file"') f
LEFT JOIN snapshots g ON g.role = 'guide'
     AND g.id = (SELECT json_extract(json, '$') FROM settings WHERE key = 'guide.pob_snapshot_id')
WHERE c.own = 1 AND c.name <> 'My character'
  AND (SELECT COUNT(*) FROM characters WHERE name <> 'My character') = 1;
