"""
Fetch pitcher and team features for strikeout prediction.

Primary source: MLB Stats API (official, reliable, no IP blocking)
Enhancement:    pybaseball / FanGraphs (optional — graceful degradation)

All data is cached in Supabase (feature_cache table) for 24 hours
to avoid hammering external APIs on every prediction run.
"""
import requests
import logging
import json
from datetime import date as date_type

log = logging.getLogger(__name__)
MLB_BASE = "https://statsapi.mlb.com/api/v1"

# League-average constants (2024-2025 MLB)
LEAGUE_AVG_K9       = 9.0
LEAGUE_AVG_K_PCT    = 0.232   # batters' K rate
LEAGUE_AVG_SWSTR    = 0.114   # swinging-strike rate
DEFAULT_IP          = 5.5     # assumed innings per start if unknown


# ── MLB Stats API helpers ──────────────────────────────────────────────────────

def _mlb_get(path: str, params: dict = None, timeout: int = 12):
    try:
        r = requests.get(f"{MLB_BASE}/{path}", params=params or {}, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log.warning(f"MLB API {path} failed: {e}")
        return {}


def get_pitcher_season_stats(pitcher_id: int, year: int = None) -> dict:
    """Season-level pitching stats from MLB Stats API."""
    year = year or date_type.today().year
    data = _mlb_get(f"people/{pitcher_id}/stats", {
        "stats": "season", "group": "pitching",
        "season": year, "sportId": 1,
    })
    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        ip   = float(stat.get("inningsPitched") or 0)
        so   = int(stat.get("strikeOuts") or 0)
        gs   = int(stat.get("gamesStarted") or 1)
        return {
            "ip":           ip,
            "so_season":    so,
            "gs":           gs,
            "k_per_9":      round(so / ip * 9, 2) if ip > 0 else LEAGUE_AVG_K9,
            "k_per_start":  round(so / gs, 2) if gs > 0 else 5.0,
            "era":          float(stat.get("era") or 4.5),
            "whip":         float(stat.get("whip") or 1.3),
            "bb_per_9":     round(int(stat.get("baseOnBalls") or 0) / ip * 9, 2) if ip > 0 else 3.0,
        }
    except Exception:
        return {}


def get_pitcher_recent_starts(pitcher_id: int, n: int = 5, year: int = None) -> dict:
    """Last N starts from the pitcher's game log."""
    year = year or date_type.today().year
    data = _mlb_get(f"people/{pitcher_id}/stats", {
        "stats": "gameLog", "group": "pitching",
        "season": year, "sportId": 1, "gameType": "R",
    })
    try:
        splits = data["stats"][0]["splits"]
        # keep only starts (gamesStarted > 0)
        starts = [s for s in splits if int(s["stat"].get("gamesStarted") or 0) > 0]
        recent = starts[-n:]
        if not recent:
            return {}
        ks = [int(s["stat"].get("strikeOuts") or 0) for s in recent]
        ip = [float(s["stat"].get("inningsPitched") or 0) for s in recent]
        return {
            "recent_ks":      ks,
            "recent_avg_ks":  round(sum(ks) / len(ks), 2),
            "recent_avg_ip":  round(sum(ip) / len(ip), 2),
            "recent_n":       len(recent),
        }
    except Exception:
        return {}


def get_team_k_pct(team_id: int, year: int = None) -> float:
    """Opposing team's batter K rate (strikeOuts / plateAppearances)."""
    year = year or date_type.today().year
    data = _mlb_get(f"teams/{team_id}/stats", {
        "stats": "season", "group": "hitting",
        "season": year, "gameType": "R",
    })
    try:
        stat = data["stats"][0]["splits"][0]["stat"]
        so = int(stat.get("strikeOuts") or 0)
        pa = int(stat.get("plateAppearances") or 1)
        return round(so / pa, 4) if pa > 0 else LEAGUE_AVG_K_PCT
    except Exception:
        return LEAGUE_AVG_K_PCT


# ── pybaseball enhancement (optional) ─────────────────────────────────────────

def _get_fg_stats(year: int) -> dict:
    """
    Pull FanGraphs season pitching stats via pybaseball.
    Returns a dict keyed by last name (lowercased) → {swstr_pct, k_pct, stuff_plus}.
    Cached in Supabase for 24 hours.
    """
    import db
    cache_key = f"fg_pitching_{year}"
    cached = db.get_feature_cache(cache_key)
    if cached:
        return cached

    try:
        from pybaseball import pitching_stats
        df = pitching_stats(year, qual=20)
        df.columns = [c.replace("%", "_pct").replace("/", "_per_") for c in df.columns]

        result = {}
        for _, row in df.iterrows():
            name = str(row.get("Name", "")).lower()
            swstr = row.get("SwStr_pct")
            kpct  = row.get("K_pct")
            stuff = row.get("Stuff+")
            result[name] = {
                "swstr_pct":  float(swstr) / 100 if swstr else None,
                "k_pct_fg":   float(kpct)  / 100 if kpct  else None,
                "stuff_plus": float(stuff)        if stuff else None,
            }

        db.set_feature_cache(cache_key, result, ttl_hours=24)
        log.info(f"Cached FanGraphs stats for {len(result)} pitchers ({year})")
        return result

    except Exception as e:
        log.debug(f"pybaseball FanGraphs pull failed: {e}")
        return {}


def get_fg_features(pitcher_name: str, year: int = None) -> dict:
    """Look up FanGraphs features for a pitcher by name."""
    year = year or date_type.today().year
    fg = _get_fg_stats(year)
    if not fg:
        return {}

    # Try full name, then last name
    name_lower = pitcher_name.lower()
    if name_lower in fg:
        return {k: v for k, v in fg[name_lower].items() if v is not None}

    parts = pitcher_name.split()
    if parts:
        last = parts[-1].lower()
        for key, val in fg.items():
            if last in key:
                return {k: v for k, v in val.items() if v is not None}

    return {}


# ── Main feature assembly ──────────────────────────────────────────────────────

def get_pitcher_rest_days(pitcher_id: int, game_date: date_type = None, year: int = None) -> int | None:
    """Days since pitcher's last start."""
    year = year or date_type.today().year
    game_date = game_date or date_type.today()
    data = _mlb_get(f"people/{pitcher_id}/stats", {
        "stats": "gameLog", "group": "pitching",
        "season": year, "sportId": 1, "gameType": "R",
    })
    try:
        splits = data["stats"][0]["splits"]
        starts = [s for s in splits if int(s["stat"].get("gamesStarted") or 0) > 0]
        if not starts:
            return None
        last_date_str = starts[-1].get("date", "")[:10]
        if not last_date_str:
            return None
        from datetime import datetime
        last = datetime.strptime(last_date_str, "%Y-%m-%d").date()
        return (game_date - last).days
    except Exception:
        return None


def get_features(pitcher_id: int, pitcher_name: str,
                 team_id: int = None, opponent_id: int = None,
                 is_home: bool = False, home_team: str = "",
                 game_date: date_type = None, year: int = None) -> dict:
    """
    Assemble the full feature vector for one pitcher.
    Combines MLB Stats API data (reliable) with pybaseball (optional).
    """
    year = year or date_type.today().year

    season    = get_pitcher_season_stats(pitcher_id, year)
    recent    = get_pitcher_recent_starts(pitcher_id, n=5, year=year)
    opp_k     = get_team_k_pct(opponent_id, year) if opponent_id else LEAGUE_AVG_K_PCT
    fg        = get_fg_features(pitcher_name, year)
    rest_days = get_pitcher_rest_days(pitcher_id, game_date, year)

    features = {
        **season,
        **recent,
        "opp_k_pct": opp_k,
        "is_home":   is_home,
        "home_team": home_team,
        "rest_days": rest_days,
        **fg,
    }

    # Defaults for anything missing
    features.setdefault("k_per_9",      LEAGUE_AVG_K9)
    features.setdefault("recent_avg_ip", DEFAULT_IP)
    features.setdefault("opp_k_pct",    LEAGUE_AVG_K_PCT)

    return features
