"""
Daily orchestrator — two runs per day:

  Morning (~10 AM ET):  run_predictions()  → generate picks for today's games
  Evening (~11 PM ET):  run_results()      → fetch actuals, update accuracy

Can be triggered via:
  - POST /api/run/predict (HTTP endpoint, called by external cron or dashboard)
  - POST /api/run/results
  - python -m mlb.runner predict   (local CLI)
  - python -m mlb.runner results
"""
import logging
import sys
from datetime import date as date_type

import db
from mlb.schedule  import get_probable_pitchers
from mlb.features  import get_features
from mlb.predictor import predict_ks
from mlb.odds      import get_todays_odds, match_pitcher_odds
from mlb.scorer    import score_prediction
from mlb.results   import process_results

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def run_predictions(game_date=None) -> list:
    """
    Generate strikeout predictions for all probable starters on game_date.
    Returns the list of prediction dicts saved.
    """
    db.flush_sync_queue()

    if game_date is None:
        game_date = date_type.today()

    year = game_date.year
    log.info(f"=== Prediction run for {game_date} ===")
    db.append_log(f"Prediction run started for {game_date}", source="predictor")

    pitchers = get_probable_pitchers(game_date)
    if not pitchers:
        msg = f"No probable pitchers found for {game_date}"
        log.warning(msg)
        db.append_log(msg, level="WARNING", source="predictor")
        return []

    log.info(f"Found {len(pitchers)} probable pitchers")

    # Clear stale predictions for this date before generating new ones
    deleted = db.delete_predictions_for_date(game_date.isoformat(), sport="mlb")
    log.info(f"Cleared {deleted} stale MLB predictions for {game_date}")

    # Fetch all today's odds once (single API call batch)
    all_odds = get_todays_odds()
    log.info(f"Odds available for {len(all_odds)} games")

    predictions = []
    errors = 0

    for pitcher in pitchers:
        name = pitcher.get("pitcher_name", "?")
        try:
            # 1. Features
            features = get_features(
                pitcher_id   = pitcher["pitcher_id"],
                pitcher_name = name,
                team_id      = pitcher.get("team_id"),
                opponent_id  = pitcher.get("opponent_id"),
                is_home      = pitcher.get("is_home", False),
                home_team    = pitcher["team"] if pitcher.get("is_home") else pitcher["opponent"],
                game_date    = game_date,
                year         = year,
            )

            # 2. Prediction
            predicted_ks, explanation = predict_ks(features)

            # 3. Odds
            odds = match_pitcher_odds(
                name,
                pitcher["team"],
                pitcher["opponent"],
                all_odds,
            )
            book_line   = odds.get("line")
            over_odds   = odds.get("over_odds")
            under_odds  = odds.get("under_odds")
            edge        = round(predicted_ks - book_line, 1) if book_line is not None else None

            # 4. AI confidence score
            ai_score, ai_rationale = score_prediction(
                pitcher_name = name,
                team         = pitcher["team"],
                opponent     = pitcher["opponent"],
                predicted_ks = predicted_ks,
                book_line    = book_line,
                features     = features,
            )

            pred = {
                "game_date":        pitcher["game_date"],
                "game_id":          pitcher["game_id"],
                "pitcher_mlbam_id": pitcher["pitcher_id"],
                "pitcher_name":     name,
                "team":             pitcher["team"],
                "opponent":         pitcher["opponent"],
                "is_home":          pitcher.get("is_home", False),
                "predicted_ks":     predicted_ks,
                "book_line":        book_line,
                "book_over_odds":   over_odds,
                "book_under_odds":  under_odds,
                "edge":             edge,
                "ai_score":         ai_score,
                "ai_rationale":     ai_rationale,
                "features":         {**features, **explanation, "game_datetime": pitcher.get("game_datetime", "")},
                "status":           "pending",
            }
            predictions.append(pred)
            log.info(
                f"  {name:<25} pred={predicted_ks:>4} Ks  "
                f"line={book_line or 'N/A':>4}  "
                f"edge={f'{edge:+.1f}' if edge is not None else 'N/A':>5}  "
                f"AI={ai_score}/10"
            )

        except Exception as e:
            log.error(f"Failed for {name}: {e}")
            db.append_log(f"Prediction failed for {name}: {e}", level="ERROR", source="predictor")
            errors += 1

    # Rank: by |edge| desc (biggest book disagreement first); fallback to predicted_ks
    def rank_key(p):
        e = p.get("edge")
        return abs(e) if e is not None else p.get("predicted_ks", 0)

    predictions.sort(key=rank_key, reverse=True)
    for i, pred in enumerate(predictions):
        pred["rank"] = i + 1

    # Persist
    saved = sum(1 for p in predictions if db.save_prediction(p))

    summary = f"Predictions done: {saved} saved, {errors} errors — date={game_date}"
    log.info(summary)
    db.append_log(summary, source="predictor")
    return predictions


def run_results(game_date=None) -> int:
    """Fetch actual results and update predictions for game_date."""
    db.flush_sync_queue()

    if game_date is None:
        game_date = date_type.today()

    log.info(f"=== Results run for {game_date} ===")
    db.append_log(f"Results run started for {game_date}", source="results")

    updated = process_results(game_date)
    log.info(f"Results done: {updated} predictions updated")
    return updated


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "predict"
    if cmd == "predict":
        run_predictions()
    elif cmd == "results":
        run_results()
    else:
        print(f"Unknown command: {cmd}. Use 'predict' or 'results'")
        sys.exit(1)
