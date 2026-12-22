-- 0008: which character a check was for. Additive. Older rows stay NULL: nobody recorded the character.
ALTER TABLE evaluations ADD COLUMN character_id INTEGER REFERENCES characters(id) ON DELETE SET NULL;
CREATE INDEX idx_evaluations_character ON evaluations(character_id, id);
