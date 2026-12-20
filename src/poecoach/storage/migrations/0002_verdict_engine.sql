-- 0002: verdict engine (verdict-engine.md §4.2). Additive only.
-- snapshots.source CHECK stays code|import|planner: a PoB save = 'import', a paste = 'code'.

ALTER TABLE snapshots ADD COLUMN role TEXT NOT NULL DEFAULT 'mine';  -- mine | guide
ALTER TABLE snapshots ADD COLUMN origin_path TEXT;                   -- save file path, NULL for a paste
ALTER TABLE snapshots ADD COLUMN origin_mtime_ns INTEGER;
ALTER TABLE snapshots ADD COLUMN sha256 TEXT;                        -- of the XML; dedupe
ALTER TABLE snapshots ADD COLUMN build_name TEXT;
ALTER TABLE snapshots ADD COLUMN level INTEGER;
ALTER TABLE snapshots ADD COLUMN tree_version TEXT;

CREATE TABLE gear_overrides (                                        -- Ctrl+C updates between syncs
    id          INTEGER PRIMARY KEY,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    slot        TEXT NOT NULL,
    raw         TEXT NOT NULL,
    item_hash   TEXT NOT NULL,
    ts          TEXT NOT NULL,
    UNIQUE (snapshot_id, slot)
);

ALTER TABLE evaluations ADD COLUMN verdict_json TEXT;                -- full Verdict, schema poecoach/2
ALTER TABLE evaluations ADD COLUMN guide_status TEXT;
