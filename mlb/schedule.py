"""
Fetch today's MLB games with confirmed probable pitchers.
Uses the official MLB Stats API (no key required).
"""
import requests
import logging
import statsapi
from datetime import date as date_type

log = logging.getLogger(__name__)
MLB_BASE = "https://statsapi.mlb.com/api/v1"


def get_probable_pitchers(game_date=None) -> list:
    """
    Returns a list of dicts, one per probable starting pitcher:
    {game_id, game_date, pitcher_id, pitcher_name, team, opponent,
     team_id, opponent_id, is_home}
    """
    if game_date is None:
        game_date = date_type.today()

    date_str = game_date.strftime("%Y-%m-%d")

    try:
        r = requests.get(
            f"{MLB_BASE}/schedule",
            params={
                "sportId":   1,
                "date":      date_str,
                "hydrate":   "probablePitcher,team",
                "gameType":  "R",
            },
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        log.error(f"MLB schedule fetch failed: {e}")
        return []

    pitchers = []
    for date_entry in data.get("dates", []):
        for game in date_entry.get("games", []):
            status = game.get("status", {}).get("abstractGameState", "")
            if status not in ("Preview", "Scheduled", "Pre-Game", "Warmup"):
                continue

            game_id       = str(game["gamePk"])
            game_datetime = game.get("gameDate", "")   # UTC ISO string
            teams         = game.get("teams", {})

            for side, opp_side in [("home", "away"), ("away", "home")]:
                side_data = teams.get(side, {})
                prob = side_data.get("probablePitcher", {})
                if not prob or not prob.get("id"):
                    continue

                opp_data = teams.get(opp_side, {})
                pitchers.append({
                    "game_id":       game_id,
                    "game_date":     game_date.isoformat(),
                    "game_datetime": game_datetime,
                    "pitcher_id":    int(prob["id"]),
                    "pitcher_name":  prob.get("fullName", ""),
                    "team":          side_data.get("team", {}).get("name", ""),
                    "team_id":       side_data.get("team", {}).get("id"),
                    "opponent":      opp_data.get("team", {}).get("name", ""),
                    "opponent_id":   opp_data.get("team", {}).get("id"),
                    "is_home":       side == "home",
                })

    log.info(f"Found {len(pitchers)} probable pitchers for {date_str}")
    return pitchers


def get_game_status(game_id: str) -> str:
    """Returns game status string: 'Final', 'In Progress', 'Scheduled', etc."""
    try:
        schedule = statsapi.schedule(game_id=int(game_id))
        if schedule:
            return schedule[0].get("status", "")
        return ""
    except Exception as e:
        log.warning(f"get_game_status({game_id}) failed: {e}")
        return ""
