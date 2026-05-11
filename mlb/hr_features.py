"""
Batter features for home run prediction.

Sources:
  - MLB Stats API: season HR stats, recent game log, pitcher HR/9
  - Feature cache via Supabase (24-hour TTL)
"""
import requests
import logging
from datetime import date as date_type

log = logging.getLogger(__name__)
MLB_BASE = "https://statsapi.mlb.com/api/v1"

LEAGUE_AVG_HR_PER_GAME = 0.147   # ~24 HR / 163 PA per season per batter slot
LEAGUE_AVG_HR_PER_9    = 1.20    # pitcher HR/9 league average
DEFAULT_PA_THRESHOLD   = 50      # minimum PA to include a batter
MIN_HR_RATE            = 0.04    # minimum HR/game to predict (skip slap hitters)

# Park HR factors (1.0 = neutral). Source: FanGraphs park factors 2024-25 avg.
PARK_HR_FACTOR = {
    "COL": 1.20,  # Coors Field — altitude, thin air
    "CIN": 1.12,  # Great American Ball Park — short fences
    "HOU": 1.10,  # Minute Maid Park — short left field
    "TEX": 1.10,  # Globe Life Field — hot, dry air
    "PHI": 1.08,  # Citizens Bank Park
    "BOS": 1.07,  # Fenway Park
    "MIL": 1.06,  # American Family Field (retractable roof, warm)
    "ATL": 1.05,  # Truist Park
    "CHC": 1.04,  # Wrigley Field (wind-dependent, use neutral avg)
    "LAA": 1.04,  # Angel Stadium
    "TOR": 1.03,  # Rogers Centre
    "NYY": 1.03,  # Yankee Stadium — short right-field porch
    "BAL": 1.02,  # Camden Yards
    "ARI": 1.02,  # Chase Field
    "DET": 1.01,  # Comerica Park
    "STL": 1.00,  "MIN": 1.00,  "KC": 1.00,  "CHW": 1.00,
    "CLE": 0.97,  # Progressive Field
    "LAD": 0.98,  # Dodger Stadium — marine layer
    "WSH": 0.97,  # Nationals Park
    "PIT": 0.97,  # PNC Park
    "NYM": 0.96,  # Citi Field — large dimensions
    "SF":  0.96,  # Oracle Park — marine layer, huge dimensions
    "SD":  0.95,  # Petco Park
    "OAK": 0.95,  # Oakland Coliseum
    "MIA": 0.95,  # loanDepot Park
    "SEA": 0.95,  # T-Mobile Park
    "TB":  0.94,  # Tropicana Field — artificial turf, dome
}


def _mlb_get(path: str, params: dict = None, timeout: int = 12):
    try:
        r = requests.get(f"{MLB_BASE}/{path}", params=params or {}, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning(f"MLB API {path} failed: {e}")
        return {}


def get_batter_season_stats(player_id: int, year: int = None) -> dict:
    """Season hitting stats for a batter."""
    year = year or date_type.today().year
    data = _mlb_get(f"people/{player_id}/stats", {
        "stats": "season", "group": "hitting",
        "season": year, "sportId": 1,
    })
    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        gp  = int(stat.get("gamesPlayed") or 1)
        hr  = int(stat.get("homeRuns") or 0)
        pa  = int(stat.get("plateAppearances") or 1)
        ab  = int(stat.get("atBats") or 1)
        h   = int(stat.get("hits") or 0)
        tb  = int(stat.get("totalBases") or 0)
        return {
            "gp":           gp,
            "pa":           pa,
            "hr_season":    hr,
            "hr_per_game":  round(hr / gp, 4) if gp > 0 else 0,
            "hr_per_pa":    round(hr / pa, 4) if pa > 0 else 0,
            "avg":          float(stat.get("avg") or 0),
            "slg":          float(stat.get("slg") or 0),
            "ops":          float(stat.get("ops") or 0),
            "iso":          round(float(stat.get("slg") or 0) - float(stat.get("avg") or 0), 4),
        }
    except Exception:
        return {}


def get_batter_recent_form(player_id: int, n: int = 10, year: int = None) -> dict:
    """Last N games batting stats, focusing on HR."""
    year = year or date_type.today().year
    data = _mlb_get(f"people/{player_id}/stats", {
        "stats": "gameLog", "group": "hitting",
        "season": year, "sportId": 1, "gameType": "R",
    })
    try:
        splits = data["stats"][0]["splits"]
        recent = splits[-n:]
        if not recent:
            return {}
        hrs = [int(s["stat"].get("homeRuns") or 0) for s in recent]
        return {
            "recent_hrs":      hrs,
            "recent_avg_hr":   round(sum(hrs) / len(hrs), 4),
            "recent_hr_games": sum(1 for h in hrs if h > 0),
            "recent_n":        len(recent),
        }
    except Exception:
        return {}


def get_pitcher_hr_stats(pitcher_id: int, year: int = None) -> dict:
    """Opposing pitcher's HR-allowed stats."""
    year = year or date_type.today().year
    data = _mlb_get(f"people/{pitcher_id}/stats", {
        "stats": "season", "group": "pitching",
        "season": year, "sportId": 1,
    })
    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        ip  = float(stat.get("inningsPitched") or 1)
        hr  = int(stat.get("homeRuns") or 0)
        return {
            "pitcher_hr_per_9": round(hr / ip * 9, 3) if ip > 0 else LEAGUE_AVG_HR_PER_9,
        }
    except Exception:
        return {"pitcher_hr_per_9": LEAGUE_AVG_HR_PER_9}


def get_team_batters(team_id: int, year: int = None) -> list:
    """
    Return list of active batters for a team with their player_id and name.
    Uses the team's active roster (40-man filtered to position players).
    """
    year = year or date_type.today().year
    data = _mlb_get(f"teams/{team_id}/roster", {
        "rosterType": "active", "season": year,
    })
    batters = []
    for p in data.get("roster", []):
        pos = p.get("position", {}).get("abbreviation", "")
        if pos in ("P", "TWP"):   # skip pitchers (two-way players predicted separately)
            continue
        batters.append({
            "player_id":   int(p["person"]["id"]),
            "player_name": p["person"]["fullName"],
            "position":    pos,
        })
    return batters


def get_hr_features(player_id: int, player_name: str,
                    opp_pitcher_id: int = None,
                    is_home: bool = False,
                    home_team: str = "",
                    game_date: date_type = None,
                    year: int = None) -> dict:
    """Assemble full feature vector for one batter's HR prediction."""
    year = year or date_type.today().year

    season = get_batter_season_stats(player_id, year)
    recent = get_batter_recent_form(player_id, n=10, year=year)
    pitcher_hr = get_pitcher_hr_stats(opp_pitcher_id, year) if opp_pitcher_id else {}

    features = {
        **season,
        **recent,
        **pitcher_hr,
        "is_home":   is_home,
        "home_team": home_team,
    }
    features.setdefault("hr_per_game",       LEAGUE_AVG_HR_PER_GAME)
    features.setdefault("pitcher_hr_per_9",  LEAGUE_AVG_HR_PER_9)

    return features
