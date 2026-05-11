"""
MLB Home Run prediction runner.
Generates per-game HR predictions for today's active batters.
"""
import logging
from datetime import date as date_type

import db
from mlb.schedule       import get_probable_pitchers
from mlb.hr_features    import get_team_batters, get_hr_features, MIN_HR_RATE, DEFAULT_PA_THRESHOLD
from mlb.hr_predictor   import predict_hr
from mlb.odds           import get_todays_odds, match_batter_hr_odds
from mlb.scorer         import score_hr_prediction

log = logging.getLogger(__name__)


def run_hr_predictions(game_date=None) -> list:
    """Generate HR predictions for all active power batters on game_date."""
    db.flush_sync_queue()

    if game_date is None:
        game_date = date_type.today()

    year = game_date.year
    log.info(f"=== MLB HR Prediction run for {game_date} ===")
    db.append_log(f"MLB HR prediction run started for {game_date}", source="predictor")

    # Reuse the pitcher schedule to know which teams are playing and who the starter is
    pitchers = get_probable_pitchers(game_date)
    if not pitchers:
        msg = f"MLB HR: no scheduled games found for {game_date}"
        log.warning(msg)
        db.append_log(msg, level="WARNING", source="predictor")
        return []

    log.info(f"MLB HR: {len(pitchers)} probable pitchers found")

    # Build game map: team → {game_id, opponent_id, opp_pitcher_id, is_home, home_team}
    game_map = {}
    for p in pitchers:
        team_key = p["team"]
        opp_key  = p["opponent"]
        # The pitcher's team IS the pitcher; opponent bats against them
        # Map: batters from p["opponent_id"] face p["pitcher_id"]
        opp_team_id = p.get("opponent_id")
        if opp_team_id and opp_team_id not in game_map:
            game_map[opp_team_id] = {
                "game_id":        p["game_id"],
                "game_date":      p["game_date"],
                "game_datetime":  p.get("game_datetime", ""),
                "team":           opp_key,
                "opponent":       team_key,
                "opp_pitcher_id": p["pitcher_id"],
                "is_home":        not p.get("is_home", False),
                "home_team":      p["team"] if p.get("is_home") else opp_key,
            }

    if not game_map:
        msg = f"MLB HR: could not build game map for {game_date} ({len(pitchers)} pitchers had no opponent_id)"
        log.warning(msg)
        db.append_log(msg, level="WARNING", source="predictor")
        return []

    log.info(f"MLB HR: game_map has {len(game_map)} batting teams")

    # Delete stale HR predictions before generating fresh ones
    deleted = db.delete_predictions_for_date(game_date.isoformat(), sport="mlb", prediction_type="home_runs")
    log.info(f"Cleared {deleted} stale MLB HR predictions for {game_date}")

    all_odds = get_todays_odds()

    predictions = []
    errors = 0
    seen_players = set()

    for team_id, game_info in game_map.items():
        batters = get_team_batters(team_id, year)
        for batter in batters:
            pid  = batter["player_id"]
            name = batter["player_name"]
            if pid in seen_players:
                continue
            seen_players.add(pid)
            try:
                feats = get_hr_features(
                    player_id      = pid,
                    player_name    = name,
                    opp_pitcher_id = game_info["opp_pitcher_id"],
                    is_home        = game_info["is_home"],
                    home_team      = game_info["home_team"],
                    game_date      = game_date,
                    year           = year,
                )

                # Skip slap hitters — not worth predicting
                if feats.get("hr_per_game", 0) < MIN_HR_RATE:
                    continue
                if feats.get("pa", 0) < DEFAULT_PA_THRESHOLD:
                    continue

                predicted_hr, explanation = predict_hr(feats)

                odds = match_batter_hr_odds(name, game_info["team"], game_info["opponent"], all_odds)
                book_line  = odds.get("line")
                over_odds  = odds.get("over_odds")
                under_odds = odds.get("under_odds")
                edge       = round(predicted_hr - book_line, 2) if book_line is not None else None

                ai_score, ai_rationale = score_hr_prediction(
                    player_name  = name,
                    team         = game_info["team"],
                    opponent     = game_info["opponent"],
                    predicted_hr = predicted_hr,
                    book_line    = book_line,
                    features     = feats,
                )

                pred = {
                    "sport":            "mlb",
                    "prediction_type":  "home_runs",
                    "game_date":        game_info["game_date"],
                    "game_id":          game_info["game_id"],
                    "pitcher_mlbam_id": pid,
                    "pitcher_name":     name,
                    "team":             game_info["team"],
                    "opponent":         game_info["opponent"],
                    "is_home":          game_info["is_home"],
                    "predicted_ks":     predicted_hr,
                    "book_line":        book_line,
                    "book_over_odds":   over_odds,
                    "book_under_odds":  under_odds,
                    "edge":             edge,
                    "ai_score":         ai_score,
                    "ai_rationale":     ai_rationale,
                    "features":         {**feats, **explanation,
                                         "game_datetime": game_info["game_datetime"]},
                    "status":           "pending",
                }
                predictions.append(pred)
                log.info(f"  {name:<25} HR pred={predicted_hr:.2f}  line={book_line or 'N/A'}  AI={ai_score}/10")

            except Exception as e:
                log.error(f"MLB HR failed for {name}: {e}")
                errors += 1

    # Rank by predicted HR descending
    predictions.sort(key=lambda p: p.get("predicted_ks", 0), reverse=True)
    for i, pred in enumerate(predictions):
        pred["rank"] = i + 1

    saved = sum(1 for p in predictions if db.save_prediction(p))
    summary = f"MLB HR predictions done: {saved} saved, {errors} errors — {game_date}"
    log.info(summary)
    db.append_log(summary, source="predictor")
    return predictions
