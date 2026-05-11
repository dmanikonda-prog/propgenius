"""
Fetch NBA player points O/U lines from The Odds API.
Sport key: basketball_nba  |  Market: player_points
"""
import os
import requests
import logging
from difflib import SequenceMatcher

log = logging.getLogger(__name__)
ODDS_BASE = "https://api.the-odds-api.com/v4"


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def get_todays_nba_odds() -> dict:
    """
    Returns {event_id: {home_team, away_team, players: {name: {line, over_odds, under_odds}}}}
    """
    api_key = os.environ.get("ODDS_API_KEY", "")
    if not api_key:
        log.warning("ODDS_API_KEY not set — NBA odds unavailable")
        return {}

    try:
        r = requests.get(
            f"{ODDS_BASE}/sports/basketball_nba/events",
            params={"apiKey": api_key, "dateFormat": "iso"},
            timeout=15,
        )
        if r.status_code in (401, 404, 422):
            log.warning(f"NBA Odds API events: {r.status_code}")
            return {}
        r.raise_for_status()
        events = r.json()
    except Exception as e:
        log.warning(f"NBA Odds API events failed: {e}")
        return {}

    if not events:
        return {}

    log.info(f"NBA Odds API: {len(events)} events")
    results = {}

    for event in events:
        event_id  = event.get("id", "")
        home_team = event.get("home_team", "")
        away_team = event.get("away_team", "")

        try:
            pr = requests.get(
                f"{ODDS_BASE}/sports/basketball_nba/events/{event_id}/odds",
                params={
                    "apiKey":     api_key,
                    "regions":    "us",
                    "markets":    "player_points",
                    "oddsFormat": "american",
                },
                timeout=15,
            )
            if pr.status_code in (404, 422):
                continue
            pr.raise_for_status()
            prop_data = pr.json()
        except Exception as e:
            log.debug(f"NBA props failed for {event_id}: {e}")
            continue

        player_odds = {}
        for book in prop_data.get("bookmakers", []):
            for market in book.get("markets", []):
                if market.get("key") != "player_points":
                    continue
                for outcome in market.get("outcomes", []):
                    pname = outcome.get("description", "")
                    otype = outcome.get("name", "").lower()
                    point = outcome.get("point")
                    price = outcome.get("price")
                    if not pname:
                        continue
                    if pname not in player_odds:
                        player_odds[pname] = {}
                    if point is not None:
                        player_odds[pname]["line"] = point
                    if otype == "over" and price is not None:
                        player_odds[pname]["over_odds"] = price
                    elif otype == "under" and price is not None:
                        player_odds[pname]["under_odds"] = price
            if player_odds:
                break

        if player_odds:
            results[event_id] = {
                "home_team": home_team,
                "away_team": away_team,
                "players":   player_odds,
            }

    log.info(f"NBA Odds: props for {len(results)} games")
    return results


def match_player_odds(player_name: str, team_abbr: str, opponent_abbr: str, all_odds: dict) -> dict:
    best, best_score = {}, 0.0
    for event_id, event in all_odds.items():
        home = event.get("home_team", "")
        away = event.get("away_team", "")
        team_score = max(
            _sim(team_abbr, home) + _sim(opponent_abbr, away),
            _sim(team_abbr, away) + _sim(opponent_abbr, home),
        ) / 2.0
        if team_score < 0.3:
            continue
        for pname, odds in event.get("players", {}).items():
            name_score = _sim(pname, player_name)
            combined   = team_score * 0.25 + name_score * 0.75
            if combined > best_score:
                best_score = combined
                best = odds
    return best if best_score > 0.65 else {}


def match_player_three_odds(player_name: str, team_abbr: str, opponent_abbr: str, all_odds: dict) -> dict:
    """Stub — returns empty until 3PM odds are wired to The Odds API player props."""
    return {}
