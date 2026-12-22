-- 0012: index only the item checks of a remade character still to be asked about, so the once-a-second
-- question (core/services.py `_remade`) does not read every check of the character. Additive.
CREATE INDEX idx_evaluations_stale ON evaluations(character_id) WHERE stale = 1;
