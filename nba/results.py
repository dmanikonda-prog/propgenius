"""
Fetch actual NBA player points after games complete and update predictions.
Uses the NBA CDN live boxscore endpoint (no API key, no rate limits, no library bugs).
"""
import requests
import logging
from datetime import date as date_type

import db

log = logging.getLogger(__name__)
CDN_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{game_id}.json"


def _get_boxscore(game_id: str) -> dict:
    """Fetch boxscore from NBA CDN. Returns {} on failure."""
    try:
        r = requests.get(CDN_URL.format(game_id=game_id), timeout=15)
        r.raise_for_status()
        return r.json().get("game", {})
    except Exception as e:
        log.warning(f"NBA CDN boxscore failed for {game_id}: {e}")
        return {}


def is_game_final(game_id: str) -> bool:
    """gameStatus == 3 means Final."""
    game = _get_boxscore(game_id)
    return game.get("gameStatus") == 3


def get_player_pts_from_boxscore(game_id: str) -> dict:
    """Returns {player_id: actual_pts} for all players in a completed game."""
    game = _get_boxscore(game_id)
    result = {}
    for side in ("homeTeam", "awayTeam"):
        for player in game.get(side, {}).get("players", []):
            pid = player.get("personId")
            pts = player.get("statistics", {}).get("points")
            if pid and pts is not None:
                result[int(pid)] = int(pts)
    return result


def process_results(game_date=None) -> int:
    """Fetch actuals for all pending NBA predictions on game_date."""
    if game_date is None:
        game_date = date_type.today()

    date_str    = game_date.isoformat()
    predictions = db.get_predictions_by_date(date_str, sport="nba")
    pending     = [p for p in predictions if p.get("status") == "pending"]

    if not pending:
        log.info(f"No pending NBA predictions for {date_str}")
        return 0

    log.info(f"Checking NBA results for {len(pending)} predictions on {date_str}")

    boxscore_cache: dict = {}
    updated = 0

    for pred in pending:
        game_id   = pred.get("game_id", "")
        player_id = int(pred.get("pitcher_mlbam_id", 0))

        if game_id not in boxscore_cache:
            if not is_game_final(game_id):
                log.debug(f"NBA game {game_id} not final yet")
                boxscore_cache[game_id] = {}
                continue
            boxscore_cache[game_id] = get_player_pts_from_boxscore(game_id)

        pts_map = boxscore_cache.get(game_id, {})
        if player_id not in pts_map:
            log.debug(f"Player {player_id} not found in boxscore for game {game_id}")
            continue

        actual_pts = pts_map[player_id]
        predicted  = pred.get("predicted_ks")
        book_line  = pred.get("book_line")

        abs_error = round(abs(actual_pts - predicted), 1) if predicted is not None else None

        over_under = None
        if book_line is not None:
            if actual_pts > book_line:
                over_under = "over"
            elif actual_pts < book_line:
                over_under = "under"
            else:
                over_under = "push"

        db.update_prediction_result(
            pred_id           = pred["id"],
            actual_ks         = actual_pts,
            abs_error         = abs_error,
            over_under_result = over_under,
        )
        log.info(f"  {pred['pitcher_name']}: pred={predicted} | actual={actual_pts} | {over_under or 'no line'}")
        updated += 1

    db.append_log(f"NBA results {date_str}: {updated}/{len(pending)} updated", source="results")
    return updated
