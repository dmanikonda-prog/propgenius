"""
MLB batter home run prediction model.

Expected HR is a per-game probability × expected frequency.
The output is a decimal like 0.25 (meaning ~25% chance of at least 1 HR,
or 0.25 expected home runs this game). Book line is typically 0.5.

Factors:
  1. Season HR/game           — baseline power rate
  2. Opponent pitcher HR/9    — how HR-prone is the opposing pitcher
  3. Park HR factor           — park-specific HR environment
  4. Home/Away                — slight home advantage for power
  5. ISO                      — isolated power as quality signal
  6. Recent form              — last 10 games HR average (40% weight)
"""

LEAGUE_AVG_HR_PER_GAME = 0.147
LEAGUE_AVG_HR_PER_9    = 1.20
MAX_PREDICTED_HR       = 2.5

PARK_HR_FACTOR = {
    "COL": 1.20, "CIN": 1.12, "HOU": 1.10, "TEX": 1.10,
    "PHI": 1.08, "BOS": 1.07, "MIL": 1.06, "ATL": 1.05,
    "CHC": 1.04, "LAA": 1.04, "TOR": 1.03, "NYY": 1.03,
    "BAL": 1.02, "ARI": 1.02, "DET": 1.01,
    "STL": 1.00, "MIN": 1.00, "KC":  1.00, "CHW": 1.00,
    "CLE": 0.97, "LAD": 0.98, "WSH": 0.97, "PIT": 0.97,
    "NYM": 0.96, "SF":  0.96, "SD":  0.95, "OAK": 0.95,
    "MIA": 0.95, "SEA": 0.95, "TB":  0.94,
}


def predict_hr(features: dict) -> tuple:
    """Returns (predicted_hr: float, explanation: dict)."""
    hr_per_game      = features.get("hr_per_game",      LEAGUE_AVG_HR_PER_GAME)
    pitcher_hr_per_9 = features.get("pitcher_hr_per_9", LEAGUE_AVG_HR_PER_9)
    recent_avg_hr    = features.get("recent_avg_hr")
    iso              = features.get("iso",  0.150)
    is_home          = features.get("is_home",   False)
    home_team        = features.get("home_team", "")

    # Opposing pitcher HR factor
    pitcher_factor = pitcher_hr_per_9 / LEAGUE_AVG_HR_PER_9
    pitcher_factor = max(0.60, min(1.60, pitcher_factor))

    # Park factor
    park_factor = PARK_HR_FACTOR.get(home_team, 1.00)

    # Home advantage (~4% more HRs at home)
    home_factor = 1.04 if is_home else 0.96

    # ISO quality signal (league avg ISO ~0.150)
    iso_factor = iso / 0.150 if iso > 0 else 1.0
    iso_factor = max(0.70, min(1.40, iso_factor))

    formula_hr = hr_per_game * pitcher_factor * park_factor * home_factor * iso_factor

    # Blend with recent form (last 10 games, 40% weight)
    if recent_avg_hr is not None:
        prediction = 0.60 * formula_hr + 0.40 * recent_avg_hr
    else:
        prediction = formula_hr

    prediction = max(0.0, min(MAX_PREDICTED_HR, prediction))

    explanation = {
        "base_hr_per_game": round(hr_per_game, 4),
        "pitcher_factor":   round(pitcher_factor, 3),
        "park_factor":      round(park_factor, 3),
        "home_factor":      round(home_factor, 3),
        "iso_factor":       round(iso_factor, 3),
        "formula_hr":       round(formula_hr, 4),
        "recent_avg_hr":    round(recent_avg_hr, 4) if recent_avg_hr is not None else None,
        "blend_weight":     "60% formula / 40% recent" if recent_avg_hr is not None else "100% formula",
    }

    return round(prediction, 2), explanation
