-- 0004: 0003 only copied gear_overrides of snapshots with a character_id, but snapshots are stored
-- without one. Carry the newest 'mine' snapshot's overrides under the placeholder 'My character'
-- (the app moves them to the real character when the log first names one). Rows 0003 already
-- copied win; gear_overrides is left in place.

INSERT OR IGNORE INTO characters (name)
SELECT 'My character'
WHERE EXISTS (
    SELECT 1 FROM gear_overrides
    WHERE snapshot_id = (SELECT id FROM snapshots WHERE role = 'mine'
                         ORDER BY taken_at DESC, id DESC LIMIT 1)
);

INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts)
SELECT (SELECT id FROM characters WHERE name = 'My character'), g.slot, g.raw, g.item_hash, g.ts
FROM gear_overrides g
WHERE g.snapshot_id = (SELECT id FROM snapshots WHERE role = 'mine'
                       ORDER BY taken_at DESC, id DESC LIMIT 1)
ON CONFLICT (character_id, slot) DO NOTHING;
