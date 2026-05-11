"""
NBA player points prediction using a weighted formula.

Factors considered:
  1. Season PPG            — baseline scoring ability
  2. Opponent defense      — pts allowed per game vs league avg
  3. Home/Away             — home court advantage
  4. Pace of play          — faster game = more possessions = more pts
  5. Recent form           — last 5 games avg pts (40% weight)
  6. Minutes adjustment    — if player is getting more/fewer minutes recently
  7. Rest days             — back-to-backs reduce output ~4%
"""

LEAGUE_AVG_PTS_ALL  = 113.0
LEAGUE_AVG_PACE     = 99.5
LEAGUE_AVG_3PM_PER_PLAYER = 1.8   # per game per player, 2025-26
EXPECTED_MIN        = 32.0   # typical starter minutes
MAX_PREDICTED_PTS   = 60.0
MAX_PREDICTED_3PM   = 12.0


def predict_pts(features: dict) -> tuple:
    """Returns (predicted_pts: float, explanation: dict)."""
    season_ppg    = features.get("season_ppg",     20.0)
    season_avg_min = features.get("season_avg_min", EXPECTED_MIN)
    opp_pts_all   = features.get("opp_pts_all",    LEAGUE_AVG_PTS_ALL)
    is_home       = features.get("is_home",         False)
    avg_pace      = features.get("avg_pace",        LEAGUE_AVG_PACE)
    recent_avg    = features.get("recent_avg_pts")
    recent_avg_min = features.get("recent_avg_min")
    rest_days     = features.get("rest_days")

    # 1. Opponent defense adjustment (weak defense = more pts)
    opp_factor = LEAGUE_AVG_PTS_ALL / opp_pts_all if opp_pts_all > 0 else 1.0
    opp_factor = max(0.80, min(1.20, opp_factor))

    # 2. Home court advantage
    home_factor = 1.03 if is_home else 0.97

    # 3. Pace adjustment (faster pace = more scoring opportunities)
    pace_factor = avg_pace / LEAGUE_AVG_PACE
    pace_factor = max(0.92, min(1.08, pace_factor))

    formula_pred = season_ppg * opp_factor * home_factor * pace_factor

    # 4. Minutes adjustment — if recent minutes differ from season norm
    min_factor = 1.0
    if recent_avg_min is not None and season_avg_min and season_avg_min > 0:
        min_factor = recent_avg_min / season_avg_min
        min_factor = max(0.75, min(1.25, min_factor))
        formula_pred = formula_pred * min_factor

    # 5. Rest days adjustment
    rest_factor = 1.0
    if rest_days is not None:
        if rest_days == 1:
            rest_factor = 0.96   # back-to-back
        elif rest_days >= 4:
            rest_factor = 1.02   # extra rest
    formula_pred = formula_pred * rest_factor

    # 6. Blend with recent form (last 5 games)
    if recent_avg is not None:
        prediction = 0.55 * formula_pred + 0.45 * recent_avg
    else:
        prediction = formula_pred

    prediction = max(0.0, min(MAX_PREDICTED_PTS, prediction))

    explanation = {
        "base_ppg":       round(season_ppg, 2),
        "opp_factor":     round(opp_factor, 3),
        "home_factor":    round(home_factor, 3),
        "pace_factor":    round(pace_factor, 3),
        "min_factor":     round(min_factor, 3),
        "rest_factor":    round(rest_factor, 3),
        "rest_days":      rest_days,
        "formula_pred":   round(formula_pred, 2),
        "recent_avg_pts": round(recent_avg, 2) if recent_avg is not None else None,
        "blend_weight":   "55% formula / 45% recent" if recent_avg is not None else "100% formula",
    }

    return round(prediction, 1), explanation


def predict_three_pm(features: dict) -> tuple:
    """
    Predict 3-pointers made for a player.

    Factors:
      1. Season 3PM/game      — baseline volume
      2. Opponent 3P defense  — opp 3PM allowed per player vs league avg
      3. Pace                 — faster pace = more attempts
      4. Home/Away            — slight edge at home
      5. Minutes              — if getting more/fewer minutes recently
      6. Rest days            — fatigue affects shooting
      7. Recent 3PM form      — last 5 games (40% weight)
    """
    season_3pm     = features.get("season_3pm",      LEAGUE_AVG_3PM_PER_PLAYER)
    season_avg_min = features.get("season_avg_min",  EXPECTED_MIN)
    opp_3pm_allow  = features.get("opp_3pm_allowed", LEAGUE_AVG_3PM_PER_PLAYER)
    avg_pace       = features.get("avg_pace",         LEAGUE_AVG_PACE)
    is_home        = features.get("is_home",           False)
    recent_avg_3pm = features.get("recent_avg_3pm")
    recent_avg_min = features.get("recent_avg_min")
    rest_days      = features.get("rest_days")

    # Opponent 3P defense (do they allow more or fewer 3PM per player?)
    opp_factor = opp_3pm_allow / LEAGUE_AVG_3PM_PER_PLAYER if LEAGUE_AVG_3PM_PER_PLAYER > 0 else 1.0
    opp_factor = max(0.70, min(1.30, opp_factor))

    # Pace factor
    pace_factor = avg_pace / LEAGUE_AVG_PACE
    pace_factor = max(0.92, min(1.08, pace_factor))

    # Home court — small shooting boost at home
    home_factor = 1.02 if is_home else 0.98

    formula_pred = season_3pm * opp_factor * pace_factor * home_factor

    # Minutes adjustment
    min_factor = 1.0
    if recent_avg_min is not None and season_avg_min and season_avg_min > 0:
        min_factor = recent_avg_min / season_avg_min
        min_factor = max(0.75, min(1.25, min_factor))
        formula_pred *= min_factor

    # Rest days
    rest_factor = 1.0
    if rest_days is not None:
        if rest_days == 1:
            rest_factor = 0.95   # back-to-back hurts shooting more than scoring
        elif rest_days >= 4:
            rest_factor = 1.02
    formula_pred *= rest_factor

    # Blend with recent form
    if recent_avg_3pm is not None:
        prediction = 0.55 * formula_pred + 0.45 * recent_avg_3pm
    else:
        prediction = formula_pred

    prediction = max(0.0, min(MAX_PREDICTED_3PM, prediction))

    explanation = {
        "base_3pm":       round(season_3pm, 2),
        "opp_factor":     round(opp_factor, 3),
        "pace_factor":    round(pace_factor, 3),
        "home_factor":    round(home_factor, 3),
        "min_factor":     round(min_factor, 3),
        "rest_factor":    round(rest_factor, 3),
        "rest_days":      rest_days,
        "formula_pred":   round(formula_pred, 2),
        "recent_avg_3pm": round(recent_avg_3pm, 2) if recent_avg_3pm is not None else None,
        "blend_weight":   "55% formula / 45% recent" if recent_avg_3pm is not None else "100% formula",
    }

    return round(prediction, 1), explanation
