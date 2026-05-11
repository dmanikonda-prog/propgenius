"""
Fetch NBA player and team features for points and 3-pointer prediction.
Primary source: nba_api (stats.nba.com)
All heavy data is cached in Supabase feature_cache for 24 hours.
"""
import time
import logging
from datetime import date as date_type

log = logging.getLogger(__name__)

NBA_SEASON          = "2025-26"
LEAGUE_AVG_PTS_ALL  = 113.0
LEAGUE_AVG_PACE     = 99.5    # possessions per 48 minutes, 2025-26 estimate
LEAGUE_AVG_3PM      = 1.8     # league average 3PM per game per player
REQUEST_DELAY       = 0.6


def _safe_call(fn, *args, **kwargs):
    for attempt in range(3):
        try:
            time.sleep(REQUEST_DELAY)
            return fn(*args, **kwargs)
        except Exception as e:
            if attempt == 2:
                raise
            log.warning(f"nba_api retry {attempt+1}: {e}")
            time.sleep(2)


# ── Team defense (pts allowed per game) ────────────────────────────────────────

def _get_team_defense(season=NBA_SEASON) -> dict:
    """Returns {team_id: pts_allowed_per_game}. Cached 24h."""
    import db
    cache_key = f"nba_team_defense_{season}"
    cached = db.get_feature_cache(cache_key)
    if cached:
        return {int(k): v for k, v in cached.items()}

    try:
        from nba_api.stats.endpoints import leaguedashteamstats
        stats = _safe_call(
            leaguedashteamstats.LeagueDashTeamStats,
            season=season,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Opponent",
            timeout=30,
        )
        df = stats.league_dash_team_stats.get_data_frame()
        result = {}
        for _, row in df.iterrows():
            result[int(row["TEAM_ID"])] = float(row.get("PTS", row.get("OPP_PTS", LEAGUE_AVG_PTS_ALL)))

        db.set_feature_cache(cache_key, {str(k): v for k, v in result.items()}, ttl_hours=24)
        log.info(f"Cached NBA team defense for {len(result)} teams")
        return result
    except Exception as e:
        log.warning(f"NBA team defense fetch failed: {e}")
        return {}


# ── Team pace (possessions per 48 min) ─────────────────────────────────────────

def _get_team_pace(season=NBA_SEASON) -> dict:
    """Returns {team_id: pace}. Cached 24h."""
    import db
    cache_key = f"nba_team_pace_{season}"
    cached = db.get_feature_cache(cache_key)
    if cached:
        return {int(k): v for k, v in cached.items()}

    try:
        from nba_api.stats.endpoints import leaguedashteamstats
        stats = _safe_call(
            leaguedashteamstats.LeagueDashTeamStats,
            season=season,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Advanced",
            timeout=30,
        )
        df = stats.league_dash_team_stats.get_data_frame()
        result = {}
        for _, row in df.iterrows():
            pace = row.get("PACE")
            if pace is not None:
                result[int(row["TEAM_ID"])] = float(pace)

        if result:
            db.set_feature_cache(cache_key, {str(k): v for k, v in result.items()}, ttl_hours=24)
            log.info(f"Cached NBA team pace for {len(result)} teams")
        return result
    except Exception as e:
        log.warning(f"NBA team pace fetch failed: {e}")
        return {}


# ── Player recent form ──────────────────────────────────────────────────────────

def get_player_recent_form(player_id: int, n: int = 5, season=NBA_SEASON) -> dict:
    """Last N games for a player — includes pts, 3PM, minutes, rest days."""
    try:
        from nba_api.stats.endpoints import playergamelogs
        logs = _safe_call(
            playergamelogs.PlayerGameLogs,
            player_id_nullable=player_id,
            season_nullable=season,
            timeout=30,
        )
        df = logs.player_game_logs.get_data_frame()
        if df.empty:
            return {}

        recent = df.head(n)
        pts        = recent["PTS"].tolist()     if "PTS"  in recent.columns else []
        fg3m       = recent["FG3M"].tolist()    if "FG3M" in recent.columns else []
        min_played = recent["MIN"].tolist()     if "MIN"  in recent.columns else []

        # Rest days: days between most recent game and the one before
        rest_days = None
        if "GAME_DATE" in df.columns and len(df) >= 2:
            try:
                from datetime import datetime
                d0 = datetime.strptime(str(df.iloc[0]["GAME_DATE"])[:10], "%Y-%m-%d")
                d1 = datetime.strptime(str(df.iloc[1]["GAME_DATE"])[:10], "%Y-%m-%d")
                rest_days = (d0 - d1).days
            except Exception:
                pass

        return {
            "recent_pts":        [float(p) for p in pts],
            "recent_avg_pts":    round(sum(float(p) for p in pts) / len(pts), 2) if pts else None,
            "recent_avg_3pm":    round(sum(float(t) for t in fg3m) / len(fg3m), 2) if fg3m else None,
            "recent_avg_min":    round(sum(float(m) for m in min_played) / len(min_played), 1) if min_played else None,
            "recent_n":          len(pts),
            "rest_days":         rest_days,
        }
    except Exception as e:
        log.warning(f"NBA player {player_id} game log failed: {e}")
        return {}


def _get_opp_three_defense(season=NBA_SEASON) -> dict:
    """Returns {team_id: opp_3pm_per_game} — how many 3s opponents make vs this team."""
    import db
    cache_key = f"nba_opp_3pm_{season}"
    cached = db.get_feature_cache(cache_key)
    if cached:
        return {int(k): v for k, v in cached.items()}
    try:
        from nba_api.stats.endpoints import leaguedashteamstats
        stats = _safe_call(
            leaguedashteamstats.LeagueDashTeamStats,
            season=season,
            per_mode_detailed="PerGame",
            measure_type_detailed_defense="Opponent",
            timeout=30,
        )
        df = stats.league_dash_team_stats.get_data_frame()
        result = {}
        for _, row in df.iterrows():
            opp_3pm = row.get("FG3M")
            if opp_3pm is not None:
                result[int(row["TEAM_ID"])] = float(opp_3pm)
        if result:
            db.set_feature_cache(cache_key, {str(k): v for k, v in result.items()}, ttl_hours=24)
        return result
    except Exception as e:
        log.warning(f"NBA opp 3PM defense fetch failed: {e}")
        return {}


# ── Main feature assembly ───────────────────────────────────────────────────────

def get_features(player_id: int, player_name: str, season_ppg: float,
                 season_avg_min: float, team_id: int, opponent_id: int,
                 is_home: bool, season=NBA_SEASON) -> dict:
    """Assemble full feature vector for a player (points + 3PM)."""
    recent        = get_player_recent_form(player_id, n=5, season=season)
    team_defense  = _get_team_defense(season)
    team_pace     = _get_team_pace(season)
    opp_3pm_def   = _get_opp_three_defense(season)

    opp_pts_all   = team_defense.get(opponent_id, LEAGUE_AVG_PTS_ALL)
    team_pace_v   = team_pace.get(team_id,     LEAGUE_AVG_PACE)
    opp_pace_v    = team_pace.get(opponent_id, LEAGUE_AVG_PACE)
    avg_pace      = (team_pace_v + opp_pace_v) / 2
    opp_3pm_allow = opp_3pm_def.get(opponent_id, LEAGUE_AVG_3PM * 5)  # team total, not per player

    return {
        "season_ppg":      season_ppg,
        "season_avg_min":  season_avg_min,
        "opp_pts_all":     opp_pts_all,
        "opp_3pm_allowed": round(opp_3pm_allow, 2),
        "is_home":         is_home,
        "team_pace":       round(team_pace_v, 1),
        "opp_pace":        round(opp_pace_v, 1),
        "avg_pace":        round(avg_pace, 1),
        **recent,
    }


def get_three_features(player_id: int, season_3pm: float, season_3pa: float,
                       season_avg_min: float, team_id: int, opponent_id: int,
                       is_home: bool, season=NBA_SEASON) -> dict:
    """Feature vector specifically for 3-pointer prediction."""
    recent       = get_player_recent_form(player_id, n=5, season=season)
    team_pace    = _get_team_pace(season)
    opp_3pm_def  = _get_opp_three_defense(season)

    team_pace_v   = team_pace.get(team_id,     LEAGUE_AVG_PACE)
    opp_pace_v    = team_pace.get(opponent_id, LEAGUE_AVG_PACE)
    avg_pace      = (team_pace_v + opp_pace_v) / 2
    # Per-player opponent 3PM allowed (rough estimate: team total / 5)
    opp_3pm_allow = opp_3pm_def.get(opponent_id, LEAGUE_AVG_3PM * 5) / 5.0

    three_pct = (season_3pm / season_3pa) if season_3pa > 0 else 0.35

    return {
        "season_3pm":      season_3pm,
        "season_3pa":      season_3pa,
        "season_3pct":     round(three_pct, 4),
        "season_avg_min":  season_avg_min,
        "opp_3pm_allowed": round(opp_3pm_allow, 2),
        "is_home":         is_home,
        "team_pace":       round(team_pace_v, 1),
        "opp_pace":        round(opp_pace_v, 1),
        "avg_pace":        round(avg_pace, 1),
        **recent,
    }
