"""
Fetch MLB pitcher strikeout O/U lines from The Odds API.
Free tier: 500 requests/month — one batch of event+prop fetches per day
fits comfortably within that quota for MLB regular season.
"""
import os
import requests
import logging
from difflib import SequenceMatcher

log = logging.getLogger(__name__)
ODDS_BASE = "https://api.the-odds-api.com/v4"


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def get_todays_odds() -> dict:
    """
    Fetch all MLB pitcher strikeout props for today.

    Returns nested dict:
      { event_id: {
          "home_team": str,
          "away_team": str,
          "pitchers": {
              pitcher_name: { "line": float, "over_odds": int, "under_odds": int }
          }
        }
      }
    Returns {} if ODDS_API_KEY is missing or the API call fails.
    """
    api_key = os.environ.get("ODDS_API_KEY", "")
    if not api_key:
        log.warning("ODDS_API_KEY not set — odds unavailable")
        return {}

    # Step 1: list today's MLB events
    try:
        r = requests.get(
            f"{ODDS_BASE}/sports/baseball_mlb/events",
            params={"apiKey": api_key, "dateFormat": "iso"},
            timeout=15,
        )
        if r.status_code == 401:
            log.error("Odds API: invalid API key")
            return {}
        if r.status_code == 422:
            log.warning("Odds API: no events today or sport unavailable")
            return {}
        r.raise_for_status()
        events = r.json()
    except Exception as e:
        log.warning(f"Odds API events fetch failed: {e}")
        return {}

    if not events:
        return {}

    log.info(f"Odds API: {len(events)} MLB events found")
    results = {}

    # Step 2: fetch pitcher prop odds for each event
    for event in events:
        event_id  = event.get("id", "")
        home_team = event.get("home_team", "")
        away_team = event.get("away_team", "")

        try:
            pr = requests.get(
                f"{ODDS_BASE}/sports/baseball_mlb/events/{event_id}/odds",
                params={
                    "apiKey":      api_key,
                    "regions":     "us",
                    "markets":     "pitcher_strikeouts",
                    "oddsFormat":  "american",
                },
                timeout=15,
            )
            if pr.status_code in (404, 422):
                continue
            pr.raise_for_status()
            prop_data = pr.json()
        except Exception as e:
            log.debug(f"Odds API props failed for event {event_id}: {e}")
            continue

        pitcher_odds = {}
        for book in prop_data.get("bookmakers", []):
            for market in book.get("markets", []):
                if market.get("key") != "pitcher_strikeouts":
                    continue
                for outcome in market.get("outcomes", []):
                    pname  = outcome.get("description", "")   # pitcher name
                    otype  = outcome.get("name", "").lower()   # "over" or "under"
                    point  = outcome.get("point")
                    price  = outcome.get("price")

                    if not pname:
                        continue
                    if pname not in pitcher_odds:
                        pitcher_odds[pname] = {}
                    if point is not None:
                        pitcher_odds[pname]["line"] = point
                    if otype == "over" and price is not None:
                        pitcher_odds[pname]["over_odds"] = price
                    elif otype == "under" and price is not None:
                        pitcher_odds[pname]["under_odds"] = price
            # Use first bookmaker with props to avoid duplicate overwriting
            if pitcher_odds:
                break

        if pitcher_odds:
            results[event_id] = {
                "home_team": home_team,
                "away_team": away_team,
                "pitchers":  pitcher_odds,
            }

    log.info(f"Odds API: got props for {len(results)} games")
    return results


def match_pitcher_odds(pitcher_name: str, team: str, opponent: str, all_odds: dict) -> dict:
    """
    Find odds for a specific pitcher by fuzzy-matching team names and pitcher name.
    Returns {"line": float, "over_odds": int, "under_odds": int} or {}.
    """
    best_match = {}
    best_score = 0.0

    for event_id, event in all_odds.items():
        home = event.get("home_team", "")
        away = event.get("away_team", "")

        # Match the game (team vs opponent should map to home/away)
        team_score = max(
            _similarity(team, home) + _similarity(opponent, away),
            _similarity(team, away) + _similarity(opponent, home),
        ) / 2.0

        if team_score < 0.55:
            continue

        for pname, odds in event.get("pitchers", {}).items():
            name_score = _similarity(pname, pitcher_name)
            combined   = team_score * 0.35 + name_score * 0.65
            if combined > best_score:
                best_score  = combined
                best_match  = odds

    if best_score > 0.65 and best_match:
        return best_match
    return {}


def match_batter_hr_odds(batter_name: str, team: str, opponent: str, all_odds: dict) -> dict:
    """Stub — returns empty until HR odds are wired to The Odds API batter props."""
    return {}
