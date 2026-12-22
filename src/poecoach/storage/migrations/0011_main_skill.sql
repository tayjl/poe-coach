-- 0011: the user's main skill per pair. Additive. JSON written by core/mainstore.py; NULL = automatic.
ALTER TABLE tracked_pairs ADD COLUMN main_skills TEXT;
