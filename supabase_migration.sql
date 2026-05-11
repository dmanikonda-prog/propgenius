-- Migration: add sport column to predictions table
-- Run this in Supabase SQL editor (Run without RLS)

ALTER TABLE predictions ADD COLUMN IF NOT EXISTS sport TEXT NOT NULL DEFAULT 'mlb';

CREATE INDEX IF NOT EXISTS idx_predictions_sport       ON predictions(sport);
CREATE INDEX IF NOT EXISTS idx_predictions_sport_date  ON predictions(sport, game_date);
