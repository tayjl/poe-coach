-- 0006: only a level line seen while a roster was set marks a character as the user's own (with no
-- roster the Tailer reports party members too). Existing rows stay 0: they can't be told apart.
ALTER TABLE characters ADD COLUMN own INTEGER NOT NULL DEFAULT 0;
