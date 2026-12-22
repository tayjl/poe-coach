-- 0010: passive tree edits, per pair and build. Additive. Older rows keep pair_id NULL, so no pair
-- reads them. Pair ids are reused after a delete, so the CASCADE is required.
ALTER TABLE tree_revisions ADD COLUMN pair_id INTEGER REFERENCES tracked_pairs(id) ON DELETE CASCADE;
ALTER TABLE tree_revisions ADD COLUMN build_ref TEXT NOT NULL DEFAULT '';   -- 'code' | 'save:<normcase path>'
ALTER TABLE tree_revisions ADD COLUMN base_key TEXT NOT NULL DEFAULT '';    -- hash of the PoB tree it was made on
ALTER TABLE tree_revisions ADD COLUMN log_seen TEXT NOT NULL DEFAULT '[]';  -- log nodes known at that moment
CREATE INDEX idx_tree_rev_pair ON tree_revisions(pair_id, build_ref, id);
