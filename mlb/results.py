"""
Fetch post-game actual results (strikeouts + home runs) and update predictions.
Run after games complete (typically 10–11 PM ET).
"""
import requests
import logging
import statsapi
from datetime import date as date_type

import db
from mlb.schedule import get_game_status

log = logging.getLogger(__name__)


def get_starting_pitcher_ks(game_id: str) -> dict:
    """Returns {pitcher_mlbam_id: actual_strikeouts} for each starting pitcher."""
    try:
        data = statsapi.boxscore_data(int(game_id))
    except Exception as e:
        log.warning(f"boxscore_data({game_id}) failed: {e}")
        return {}

    result = {}
    for side in ("home", "away"):
        pitchers = data.get(f"{side}Pitchers", [])
        actual = [p for p in pitchers if p.get("personId", 0) != 0]
        if not actual:
            continue
        sp = actual[0]
        pid = sp.get("personId")
        if not pid:
            continue
        try:
            result[int(pid)] = int(sp.get("k") or 0)
        except (ValueError, TypeError):
            pass
    return result


def get_batter_hrs(game_id: str) -> dict:
    """Returns {batter_mlbam_id: actual_home_runs} for every batter in the game."""
    try:
        data = statsapi.boxscore_data(int(game_id))
    except Exception as e:
        log.warning(f"boxscore_data({game_id}) failed for HR: {e}")
        return {}

    result = {}
    for side in ("home", "away"):
        batters = data.get(f"{side}Batters", [])
        for b in batters:
            pid = b.get("personId", 0)
            if not pid:
                continue
            try:
                hrs = int(b.get("homeRuns") or b.get("hr") or 0)
                result[int(pid)] = hrs
            except (ValueError, TypeError):
                pass
    return result


def process_results(game_date=None) -> int:
    """
    For every pending MLB prediction on game_date, check if the game is final
    and update with the actual result. Handles both strikeouts and home_runs.
    Returns the number of predictions updated.
    """
    if game_date is None:
        game_date = date_type.today()

    date_str    = game_date.isoformat()
    predictions = db.get_predictions_by_date(date_str, sport="mlb")
    pending     = [p for p in predictions if p.get("status") == "pending"]

    if not pending:
        log.info(f"No pending MLB predictions for {date_str}")
        return 0

    log.info(f"Checking results for {len(pending)} pending predictions on {date_str}")

    # Cache API calls per game to avoid duplicate requests
    game_ks_cache:  dict[str, dict] = {}
    game_hr_cache:  dict[str, dict] = {}
    game_status_cache: dict[str, str] = {}

    def _is_final(game_id: str) -> bool:
        if game_id not in game_status_cache:
            game_status_cache[game_id] = get_game_status(game_id)
        return game_status_cache[game_id] in ("Final", "Game Over")

    updated = 0

    for pred in pending:
        game_id   = pred.get("game_id", "")
        pred_type = pred.get("prediction_type", "strikeouts")

        if not _is_final(game_id):
            log.debug(f"Game {game_id} not final yet")
            continue

        if pred_type == "home_runs":
            if game_id not in game_hr_cache:
                game_hr_cache[game_id] = get_batter_hrs(game_id)

            batter_id  = int(pred.get("pitcher_mlbam_id", 0))
            hr_map     = game_hr_cache.get(game_id, {})

            if batter_id not in hr_map:
                log.debug(f"No boxscore HR data for batter {batter_id} in game {game_id}")
                continue

            actual_hr  = hr_map[batter_id]
            predicted  = pred.get("predicted_ks")  # stored as predicted_ks for HR too
            book_line  = pred.get("book_line")

            abs_error = round(abs(actual_hr - predicted), 3) if predicted is not None else None

            over_under = None
            if book_line is not None:
                if actual_hr > book_line:
                    over_under = "over"
                elif actual_hr < book_line:
                    over_under = "under"
                else:
                    over_under = "push"

            db.update_prediction_result(
                pred_id           = pred["id"],
                actual_ks         = actual_hr,
                abs_error         = abs_error,
                over_under_result = over_under,
            )
            log.info(
                f"  HR {pred['pitcher_name']}: pred={predicted:.2f} | actual={actual_hr} "
                f"| error={abs_error} | {over_under or 'no line'}"
            )
            updated += 1

        else:  # strikeouts
            if game_id not in game_ks_cache:
                game_ks_cache[game_id] = get_starting_pitcher_ks(game_id)

            pitcher_id = int(pred.get("pitcher_mlbam_id", 0))
            ks_map     = game_ks_cache.get(game_id, {})

            if pitcher_id not in ks_map:
                log.debug(f"No boxscore K data for pitcher {pitcher_id} in game {game_id}")
                continue

            actual_ks = ks_map[pitcher_id]
            predicted = pred.get("predicted_ks")
            book_line = pred.get("book_line")

            abs_error = round(abs(actual_ks - predicted), 1) if predicted is not None else None

            over_under = None
            if book_line is not None:
                if actual_ks > book_line:
                    over_under = "over"
                elif actual_ks < book_line:
                    over_under = "under"
                else:
                    over_under = "push"

            db.update_prediction_result(
                pred_id           = pred["id"],
                actual_ks         = actual_ks,
                abs_error         = abs_error,
                over_under_result = over_under,
            )
            log.info(
                f"  K  {pred['pitcher_name']}: pred={predicted} | actual={actual_ks} "
                f"| error={abs_error} | {over_under or 'no line'}"
            )
            updated += 1

    db.append_log(
        f"Results processed for {date_str}: {updated}/{len(pending)} updated",
        source="results",
    )
    return updated
