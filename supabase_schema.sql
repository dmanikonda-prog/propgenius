-- ============================================================
-- ClaudeBidding — Supabase Schema
-- Project: MLB pitcher strikeout predictions
-- DB schema: public (default)
--
-- Run: Supabase dashboard → SQL Editor → paste → Run
-- ============================================================


-- ============================================================
-- 0. AUTH — Allowed users (admin-managed)
-- ============================================================

CREATE TABLE IF NOT EXISTS allowed_users (
  email       TEXT PRIMARY KEY,
  added_by    TEXT DEFAULT 'admin',
  added_at    TIMESTAMPTZ DEFAULT NOW(),
  note        TEXT
);
ALTER TABLE allowed_users DISABLE ROW LEVEL SECURITY;


-- ============================================================
-- 1. PREDICTIONS — One row per pitcher per game
-- ============================================================

CREATE TABLE IF NOT EXISTS predictions (
  id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  game_date           DATE NOT NULL,
  game_id             TEXT NOT NULL,              -- MLB Stats API gamePk
  pitcher_mlbam_id    INTEGER NOT NULL,
  pitcher_name        TEXT NOT NULL,
  team                TEXT,
  opponent            TEXT,
  is_home             BOOLEAN DEFAULT false,

  -- Prediction output
  predicted_ks        NUMERIC(4,1),
  book_line           NUMERIC(4,1),               -- O/U strikeout line
  book_over_odds      INTEGER,                    -- American odds (e.g. -115)
  book_under_odds     INTEGER,
  edge                NUMERIC(4,1),               -- predicted_ks - book_line
  rank                INTEGER,                    -- rank among today's pitchers

  -- AI scoring
  ai_score            INTEGER CHECK (ai_score BETWEEN 1 AND 10),
  ai_rationale        TEXT,

  -- Raw features used for prediction (for auditability)
  features            JSONB DEFAULT '{}',

  -- Post-game actuals (filled by results runner)
  actual_ks           INTEGER,
  abs_error           NUMERIC(4,1),
  over_under_result   TEXT CHECK (over_under_result IN ('over','under','push')),

  status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','final','cancelled')),
  created_at          TIMESTAMPTZ DEFAULT NOW(),
  updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- A pitcher appears once per game (handles doubleheaders via game_id)
CREATE UNIQUE INDEX IF NOT EXISTS idx_pred_game_pitcher
  ON predictions(game_id, pitcher_mlbam_id);

CREATE INDEX IF NOT EXISTS idx_pred_date       ON predictions(game_date DESC);
CREATE INDEX IF NOT EXISTS idx_pred_status     ON predictions(status);
CREATE INDEX IF NOT EXISTS idx_pred_date_rank  ON predictions(game_date DESC, rank);
ALTER TABLE predictions DISABLE ROW LEVEL SECURITY;

-- Auto-update updated_at on row change
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_predictions_updated_at ON predictions;
CREATE TRIGGER trg_predictions_updated_at
  BEFORE UPDATE ON predictions
  FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- ============================================================
-- 2. APP LOG — Activity log (auto-purged after 30 days)
-- ============================================================

CREATE TABLE IF NOT EXISTS app_log (
  id         BIGSERIAL PRIMARY KEY,
  logged_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  level      TEXT NOT NULL DEFAULT 'INFO'
               CHECK (level IN ('DEBUG','INFO','WARNING','ERROR')),
  message    TEXT NOT NULL,
  source     TEXT NOT NULL DEFAULT 'predictor'
               CHECK (source IN ('predictor','results','dashboard','scheduler'))
);
CREATE INDEX IF NOT EXISTS idx_app_log_time ON app_log(logged_at DESC);
ALTER TABLE app_log DISABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION purge_old_app_logs()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM app_log WHERE logged_at < NOW() - INTERVAL '30 days';
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_purge_app_logs ON app_log;
CREATE TRIGGER trg_purge_app_logs
  AFTER INSERT ON app_log
  FOR EACH STATEMENT EXECUTE FUNCTION purge_old_app_logs();


-- ============================================================
-- 3. APP SETTINGS — Configurable settings (key-value)
-- ============================================================

CREATE TABLE IF NOT EXISTS app_settings (
  key         TEXT PRIMARY KEY,
  value       TEXT NOT NULL,
  updated_at  TIMESTAMPTZ DEFAULT NOW()
);
ALTER TABLE app_settings DISABLE ROW LEVEL SECURITY;

INSERT INTO app_settings (key, value) VALUES
  ('top_n',          '10'),
  ('min_ai_score',   '6'),
  ('season_year',    '2026'),
  ('model_version',  'v1-weighted')
ON CONFLICT DO NOTHING;


-- ============================================================
-- 4. FEATURE CACHE — Pybaseball / MLB API data cache
--    Prevents hammering external APIs on every request
-- ============================================================

CREATE TABLE IF NOT EXISTS feature_cache (
  cache_key   TEXT PRIMARY KEY,
  cache_data  JSONB NOT NULL,
  cached_at   TIMESTAMPTZ DEFAULT NOW(),
  expires_at  TIMESTAMPTZ
);
ALTER TABLE feature_cache DISABLE ROW LEVEL SECURITY;


-- ============================================================
-- AUTH SETUP (manual steps in Supabase dashboard)
-- ============================================================
-- 1. Authentication → Providers → Enable Google OAuth
--    - Create credentials at console.cloud.google.com
--    - Redirect URL: https://your-project.supabase.co/auth/v1/callback
-- 2. Authentication → Settings:
--    - Disable "Enable email confirmations"
--    - Disable "Enable signups" (admin manages via allowed_users table)
-- 3. Admin email (dmanikonda@gmail.com) always has full access (hardcoded in server.py)
-- 4. Other users must be added to allowed_users via /api/admin/users
-- ============================================================


-- ============================================================
-- SUMMARY
-- ============================================================
-- allowed_users   — auth email allowlist
-- predictions     — pitcher predictions + actuals (main table)
-- app_log         — activity log, auto-purged 30 days
-- app_settings    — configurable settings (top_n, etc.)
-- feature_cache   — pybaseball/MLB API response cache
-- ============================================================
