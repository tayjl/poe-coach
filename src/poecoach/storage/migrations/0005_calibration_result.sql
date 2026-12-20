-- 0005: a calibration's causes depend on the quests, slots and tree at that moment, so the whole
-- CalibrationResult is kept (JSON, schema poecoach/2) for last_calibration(). Older rows have none.
ALTER TABLE calibrations ADD COLUMN result TEXT;
