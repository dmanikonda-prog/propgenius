-- Migration: add prediction_type to predictions table
-- Run this in Supabase Dashboard → SQL Editor

-- 1. Add prediction_type column
ALTER TABLE predictions
  ADD COLUMN IF NOT EXISTS prediction_type VARCHAR DEFAULT 'strikeouts';

-- 2. Fix existing MLB rows (already 'strikeouts' by default, but be explicit)
UPDATE predictions
  SET prediction_type = 'strikeouts'
  WHERE sport = 'mlb' AND (prediction_type IS NULL OR prediction_type = 'strikeouts');

-- 3. Fix existing NBA rows
UPDATE predictions
  SET prediction_type = 'points'
  WHERE sport = 'nba';

-- 4. Drop old unique constraint (game_id + pitcher_mlbam_id)
ALTER TABLE predictions
  DROP CONSTRAINT IF EXISTS predictions_game_id_pitcher_mlbam_id_key;

-- 5. Add new unique constraint that includes prediction_type
ALTER TABLE predictions
  ADD CONSTRAINT predictions_unique_key
  UNIQUE (game_id, pitcher_mlbam_id, prediction_type);
