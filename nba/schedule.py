"""
Fetch NBA games and players to predict.
Uses NBA CDN schedule (reliable, no rate limits) instead of nba_api scoreboards
which return empty results for playoff games.
"""
import time
import requests
import logging
from datetime import date as date_type

log = logging.getLogger(__name__)

NBA_SEASON    = "2025-26"
MIN_PPG       = 12.0
REQUEST_DELAY = 0.6

CDN_SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json"
CDN_TODAY_URL    = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"

_TEAM_ABBR = {
    1610612737: "ATL", 1610612738: "BOS", 1610612751: "BKN", 1610612766: "CHA",
    1610612741: "CHI", 1610612739: "CLE", 1610612742: "DAL", 1610612743: "DEN",
    1610612765: "DET", 1610612744: "GSW", 1610612745: "HOU", 1610612754: "IND",
    1610612746: "LAC", 1610612747: "LAL", 1610612763: "MEM", 1610612748: "MIA",
    1610612749: "MIL", 1610612750: "MIN", 1610612740: "NOP", 1610612752: "NYK",
    1610612760: "OKC", 1610612753: "ORL", 1610612755: "PHI", 1610612756: "PHX",
    1610612757: "POR", 1610612758: "SAC", 1610612759: "SAS", 1610612761: "TOR",
    1610612762: "UTA", 1610612764: "WAS",
}


def _fetch_cdn_schedule() -> list:
    """Fetch full NBA season schedule from CDN. Returns list of game dicts."""
    try:
        r = requests.get(CDN_SCHEDULE_URL, timeout=20)
        r.raise_for_status()
        return r.json().get("leagueSchedule", {}).get("gameDates", [])
    except Exception as e:
        log.warning(f"NBA CDN schedule fetch failed: {e}")
        return []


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


def get_games(game_date=None) -> list:
    """
    Returns list of NBA games on game_date.
    [{game_id, game_date, game_datetime, home_team, away_team, home_team_id, away_team_id}]
    """
    if game_date is None:
        game_date = date_type.today()

    date_str = game_date.isoformat()  # YYYY-MM-DD
    today    = date_type.today().isoformat()

    # For today try the live CDN scoreboard first, fall back to season schedule if empty
    if date_str == today:
        try:
            r = requests.get(CDN_TODAY_URL, timeout=15)
            r.raise_for_status()
            raw_games = r.json().get("scoreboard", {}).get("games", [])
            from zoneinfo import ZoneInfo
            ET = ZoneInfo("America/New_York")
            date_compact = game_date.strftime("%Y%m%d")
            games = []
            for g in raw_games:
                game_code = g.get("gameCode", "")
                if not game_code.startswith(date_compact):
                    log.debug(f"Skipping game {game_code} — not for {date_compact}")
                    continue
                game_utc_str = g.get("gameTimeUTC", "")
                if game_utc_str:
                    try:
                        from datetime import datetime
                        utc_dt = datetime.fromisoformat(game_utc_str.replace("Z", "+00:00"))
                        et_date = utc_dt.astimezone(ET).date()
                        if et_date != game_date:
                            log.debug(f"Skipping game {game_code} — ET date {et_date} != {game_date}")
                            continue
                    except Exception:
                        pass
                home_id = int(g["homeTeam"]["teamId"])
                away_id = int(g["awayTeam"]["teamId"])
                games.append({
                    "game_id":       g["gameId"],
                    "game_date":     date_str,
                    "game_datetime": g.get("gameTimeUTC", g.get("gameDateTimeUTC", "")),
                    "home_team":     g["homeTeam"]["teamTricode"],
                    "away_team":     g["awayTeam"]["teamTricode"],
                    "home_team_id":  home_id,
                    "away_team_id":  away_id,
                })
            log.info(f"NBA CDN today: {len(games)} games on {date_str}")
            if games:
                return games
            log.info("NBA CDN today returned 0 games — falling back to season schedule")
        except Exception as e:
            log.warning(f"NBA CDN today scoreboard failed: {e}")

    # For other dates (past or future) use the full season schedule
    game_dates = _fetch_cdn_schedule()
    # Date format in schedule: "MM/DD/YYYY HH:MM:SS"
    month, day, year = date_str.split("-")[1], date_str.split("-")[2], date_str.split("-")[0]
    prefix = f"{month}/{day}/{year}"

    games = []
    for gd in game_dates:
        if not gd.get("gameDate", "").startswith(prefix):
            continue
        for g in gd.get("games", []):
            home_id = int(g["homeTeam"]["teamId"])
            away_id = int(g["awayTeam"]["teamId"])
            games.append({
                "game_id":       g["gameId"],
                "game_date":     date_str,
                "game_datetime": g.get("gameDateTimeUTC", ""),
                "home_team":     g["homeTeam"]["teamTricode"],
                "away_team":     g["awayTeam"]["teamTricode"],
                "home_team_id":  home_id,
                "away_team_id":  away_id,
            })
        break

    log.info(f"NBA CDN schedule: {len(games)} games on {date_str}")
    return games


def get_players_to_predict(game_date=None) -> list:
    """
    Returns players on teams playing on game_date with season PPG >= MIN_PPG.
    """
    if game_date is None:
        game_date = date_type.today()

    games = get_games(game_date)
    if not games:
        return []

    team_game_map = {}
    for g in games:
        team_game_map[g["home_team_id"]] = {
            "game_id":       g["game_id"],
            "game_date":     g["game_date"],
            "game_datetime": g["game_datetime"],
            "opponent_id":   g["away_team_id"],
            "opponent_abbr": g["away_team"],
            "team_abbr":     g["home_team"],
            "is_home":       True,
        }
        team_game_map[g["away_team_id"]] = {
            "game_id":       g["game_id"],
            "game_date":     g["game_date"],
            "game_datetime": g["game_datetime"],
            "opponent_id":   g["home_team_id"],
            "opponent_abbr": g["home_team"],
            "team_abbr":     g["away_team"],
            "is_home":       False,
        }

    playing_team_ids = set(team_game_map.keys())

    try:
        import db as _db
        _cache_key = f"nba_player_stats_{NBA_SEASON}"
        _cached = _db.get_feature_cache(_cache_key)
        if _cached:
            import pandas as pd
            df = pd.DataFrame(_cached)
            log.info("NBA player stats loaded from cache")
        else:
            from nba_api.stats.endpoints import leaguedashplayerstats
            stats = _safe_call(
                leaguedashplayerstats.LeagueDashPlayerStats,
                season=NBA_SEASON,
                per_mode_detailed="PerGame",
                timeout=45,
            )
            df = stats.league_dash_player_stats.get_data_frame()
            _db.set_feature_cache(_cache_key, df.to_dict(orient="records"), ttl_hours=6)
            log.info(f"NBA player stats fetched and cached ({len(df)} players)")
    except Exception as e:
        log.error(f"NBA player stats fetch failed: {e}")
        return []

    players = []
    for _, row in df.iterrows():
        team_id = int(row.get("TEAM_ID", 0))
        ppg     = float(row.get("PTS", 0))
        gp      = int(row.get("GP", 0))

        if team_id not in playing_team_ids:
            continue
        if ppg < MIN_PPG:
            continue
        if gp < 5:
            continue

        game_info = team_game_map[team_id]
        players.append({
            "player_id":      int(row["PLAYER_ID"]),
            "player_name":    str(row["PLAYER_NAME"]),
            "team_id":        team_id,
            "team_abbr":      game_info["team_abbr"],
            "opponent_id":    game_info["opponent_id"],
            "opponent_abbr":  game_info["opponent_abbr"],
            "is_home":        game_info["is_home"],
            "game_id":        game_info["game_id"],
            "game_date":      game_info["game_date"],
            "game_datetime":  game_info["game_datetime"],
            "season_ppg":     ppg,
            "season_avg_min": float(row.get("MIN", 32.0)),
            "season_3pm":     float(row.get("FG3M", 0.0)),
            "season_3pa":     float(row.get("FG3A", 0.0)),
            "games_played":   gp,
        })

    log.info(f"NBA: {len(players)} players to predict (PPG >= {MIN_PPG})")
    return players
