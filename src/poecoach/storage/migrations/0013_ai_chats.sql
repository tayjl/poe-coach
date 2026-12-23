-- 0013: what the Ask page shows about a saved chat. Additive; older rows get NULL.
-- problem: why an answer is not a whole one ("Stopped", an error). NULL = a whole answer.
ALTER TABLE ai_threads ADD COLUMN character TEXT;
ALTER TABLE ai_messages ADD COLUMN backend TEXT;
ALTER TABLE ai_messages ADD COLUMN model TEXT;
ALTER TABLE ai_messages ADD COLUMN problem TEXT;
