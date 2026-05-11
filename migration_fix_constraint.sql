-- Fix: drop the old constraint that blocks 3PM/HR predictions from saving
-- The old constraint only covers (game_id, pitcher_mlbam_id) with no prediction_type,
-- so inserting a "three_pointers" row for a player that already has a "points" row fails.

-- Step 1: drop the old unique index/constraint
ALTER TABLE predictions DROP CONSTRAINT IF EXISTS idx_pred_game_pitcher;
DROP INDEX IF EXISTS idx_pred_game_pitcher;

-- Step 2: drop migration constraint (may or may not exist from previous migration)
ALTER TABLE predictions DROP CONSTRAINT IF EXISTS predictions_unique_key;
ALTER TABLE predictions DROP CONSTRAINT IF EXISTS predictions_game_id_pitcher_mlbam_id_key;

-- Step 3: add the correct 3-column constraint
ALTER TABLE predictions
  ADD CONSTRAINT predictions_unique_key
  UNIQUE (game_id, pitcher_mlbam_id, prediction_type);
