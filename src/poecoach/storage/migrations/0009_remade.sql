-- 0009: a character remade under the same name. Additive. stale: 0 = current, 1 = older than the
-- remake and the user has not answered yet, 2 = the user cleared it (hidden, never deleted).
-- Older rows get 0: a remake before this upgrade raises no question.
ALTER TABLE captured_gear ADD COLUMN stale INTEGER NOT NULL DEFAULT 0;
ALTER TABLE evaluations ADD COLUMN stale INTEGER NOT NULL DEFAULT 0;
