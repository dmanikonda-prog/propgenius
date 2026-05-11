"""
Pitcher strikeout prediction using a weighted formula.

Factors considered:
  1. Season K/9            — baseline strikeout rate
  2. Expected IP           — how long pitcher typically goes
  3. Opponent K%           — how often this lineup strikes out
  4. SwStr%                — swinging-strike rate (FanGraphs)
  5. Stuff+                — pitch quality composite (FanGraphs)
  6. Home/Away             — pitchers avg ~3% more Ks at home
  7. Ballpark K factor     — park-specific strikeout environment
  8. Rest days             — short rest reduces output, extra rest helps
  9. Recent form           — last 5 starts (35% weight)
"""

LEAGUE_AVG_K9    = 9.0
LEAGUE_AVG_K_PCT = 0.232
LEAGUE_AVG_SWSTR = 0.114
DEFAULT_IP       = 5.5
MAX_PREDICTED_KS = 18.0

# Park K factors (1.0 = neutral). Source: FanGraphs park factors 2024-25 avg.
# >1.0 = park boosts Ks, <1.0 = park suppresses Ks
_PARK_K_FACTOR = {
    # Pitcher-friendly / high-K parks
    "CHC": 1.06,  # Wrigley Field
    "NYM": 1.05,  # Citi Field
    "OAK": 1.04,  # Oakland Coliseum
    "SEA": 1.04,  # T-Mobile Park
    "TB":  1.04,  # Tropicana Field
    "BOS": 1.03,  # Fenway Park
    "PHI": 1.03,  # Citizens Bank Park
    "SF":  1.03,  # Oracle Park
    "BAL": 1.02,  # Camden Yards
    "MIA": 1.02,  # loanDepot Park
    "ARI": 1.02,  # Chase Field
    "MIL": 1.02,  # American Family Field
    # Neutral parks
    "ATL": 1.01,  "CLE": 1.01,  "CIN": 1.00,
    "DET": 1.00,  "HOU": 1.00,  "LAD": 1.00,
    "MIN": 1.00,  "NYY": 1.00,  "PIT": 1.00,
    "STL": 1.00,  "WSH": 1.00,  "TOR": 0.99,
    # Hitter-friendly / low-K parks
    "LAA": 0.98,  # Angel Stadium
    "KC":  0.98,  # Kauffman Stadium
    "TEX": 0.98,  # Globe Life Field
    "SD":  0.97,  # Petco Park
    "COL": 0.92,  # Coors Field (thin air = less pitch movement)
}


def predict_ks(features: dict) -> tuple:
    """Returns (predicted_ks: float, explanation: dict)."""
    k_per_9    = features.get("k_per_9",      LEAGUE_AVG_K9)
    avg_ip     = features.get("recent_avg_ip", DEFAULT_IP)
    opp_k_pct  = features.get("opp_k_pct",    LEAGUE_AVG_K_PCT)
    recent_avg = features.get("recent_avg_ks")
    swstr_pct  = features.get("swstr_pct")
    stuff_plus = features.get("stuff_plus")
    is_home    = features.get("is_home",       False)
    home_team  = features.get("home_team",     "")
    rest_days  = features.get("rest_days")

    # Base: strikeout rate × expected innings
    base_pred = k_per_9 * avg_ip / 9.0

    # Opponent: does this lineup K more or less than average?
    opp_factor = opp_k_pct / LEAGUE_AVG_K_PCT
    opp_factor = max(0.75, min(1.30, opp_factor))

    # Swinging-strike rate (strongest individual predictor)
    if swstr_pct is not None:
        swstr_factor = swstr_pct / LEAGUE_AVG_SWSTR
        swstr_factor = max(0.70, min(1.30, swstr_factor))
    else:
        swstr_factor = 1.0

    # Stuff+ adjustment (100 = league avg)
    if stuff_plus is not None:
        stuff_factor = stuff_plus / 100.0
        stuff_factor = max(0.80, min(1.20, stuff_factor))
    else:
        stuff_factor = 1.0

    # Home/Away: pitchers average ~3% more Ks at home
    home_factor = 1.03 if is_home else 0.97

    # Ballpark K factor (use home team's park)
    park_factor = _PARK_K_FACTOR.get(home_team, 1.00)

    # Rest days adjustment
    rest_factor = 1.0
    if rest_days is not None:
        if rest_days <= 3:
            rest_factor = 0.94   # short rest — fewer Ks
        elif rest_days >= 6:
            rest_factor = 1.03   # extra rest — sharper stuff

    formula_pred = base_pred * opp_factor * swstr_factor * stuff_factor * home_factor * park_factor * rest_factor

    # Blend with recent form (last 5 starts carry 35% weight)
    if recent_avg is not None:
        prediction = 0.65 * formula_pred + 0.35 * recent_avg
    else:
        prediction = formula_pred

    prediction = max(0.0, min(MAX_PREDICTED_KS, prediction))

    explanation = {
        "base_pred":    round(base_pred, 2),
        "opp_factor":   round(opp_factor, 3),
        "swstr_factor": round(swstr_factor, 3),
        "stuff_factor": round(stuff_factor, 3),
        "home_factor":  round(home_factor, 3),
        "park_factor":  round(park_factor, 3),
        "rest_factor":  round(rest_factor, 3),
        "rest_days":    rest_days,
        "formula_pred": round(formula_pred, 2),
        "recent_avg_ks": round(recent_avg, 2) if recent_avg is not None else None,
        "blend_weight": "65% formula / 35% recent" if recent_avg is not None else "100% formula",
    }

    return round(prediction, 1), explanation
