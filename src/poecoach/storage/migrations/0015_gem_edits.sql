-- 0015: gems the player said they socketed since a PoB save. Additive. They count on top of that
-- one snapshot, a newer save has its own gems, and for that one pair: two characters can share a
-- pasted code. JSON written by core/gemstore.py.
CREATE TABLE gem_edits (
    id          INTEGER PRIMARY KEY,
    pair_id     INTEGER NOT NULL REFERENCES tracked_pairs(id) ON DELETE CASCADE,
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    edit        TEXT NOT NULL                    -- {"gem": {...}, "group": n | null, "at": n | null}
);
CREATE INDEX idx_gem_edits ON gem_edits(pair_id, snapshot_id);
