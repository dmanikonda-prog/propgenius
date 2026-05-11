"""
NBA daily orchestrator.
  Morning (~10 AM CST):  run_predictions()  → points + 3-pointer predictions
  Night   (~11 PM CST):  run_results()
"""
import logging
import sys
from datetime import date as date_type

import db
from nba.schedule  import get_players_to_predict
from nba.features  import get_features, get_three_features
from nba.predictor import predict_pts, predict_three_pm
from nba.odds      import get_todays_nba_odds, match_player_odds, match_player_three_odds
from nba.scorer    import score_prediction
from nba.results   import process_results

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

MIN_3PM_SEASON = 0.8   # minimum season 3PM/game to predict three-pointers


def run_predictions(game_date=None) -> list:
    db.flush_sync_queue()

    if game_date is None:
        game_date = date_type.today()

    log.info(f"=== NBA Prediction run for {game_date} ===")
    db.append_log(f"NBA prediction run started for {game_date}", source="predictor")

    players = get_players_to_predict(game_date)
    if not players:
        msg = f"No NBA players found for {game_date}"
        log.warning(msg)
        db.append_log(msg, level="WARNING", source="predictor")
        return []

    log.info(f"Found {len(players)} players to predict")

    # Clear stale predictions for this date
    for ptype in ("points", "three_pointers"):
        deleted = db.delete_predictions_for_date(game_date.isoformat(), sport="nba", prediction_type=ptype)
        log.info(f"Cleared {deleted} stale NBA {ptype} predictions for {game_date}")

    all_odds = get_todays_nba_odds()

    predictions = []
    errors = 0

    for player in players:
        name = player["player_name"]
        try:
            features = get_features(
                player_id      = player["player_id"],
                player_name    = name,
                season_ppg     = player["season_ppg"],
                season_avg_min = player.get("season_avg_min", 32.0),
                team_id        = player["team_id"],
                opponent_id    = player["opponent_id"],
                is_home        = player["is_home"],
            )

            # ── Points prediction ───────────────────────────────────────────
            predicted_pts, explanation = predict_pts(features)

            odds = match_player_odds(name, player["team_abbr"], player["opponent_abbr"], all_odds)
            book_line  = odds.get("line")
            over_odds  = odds.get("over_odds")
            under_odds = odds.get("under_odds")
            edge       = round(predicted_pts - book_line, 1) if book_line is not None else None

            ai_score, ai_rationale = score_prediction(
                player_name   = name,
                team          = player["team_abbr"],
                opponent      = player["opponent_abbr"],
                predicted_pts = predicted_pts,
                book_line     = book_line,
                features      = {**features, **explanation},
            )

            pred_pts = {
                "sport":            "nba",
                "prediction_type":  "points",
                "game_date":        player["game_date"],
                "game_id":          player["game_id"],
                "pitcher_mlbam_id": player["player_id"],
                "pitcher_name":     name,
                "team":             player["team_abbr"],
                "opponent":         player["opponent_abbr"],
                "is_home":          player["is_home"],
                "predicted_ks":     predicted_pts,
                "book_line":        book_line,
                "book_over_odds":   over_odds,
                "book_under_odds":  under_odds,
                "edge":             edge,
                "ai_score":         ai_score,
                "ai_rationale":     ai_rationale,
                "features":         {**features, **explanation,
                                     "game_datetime": player.get("game_datetime", ""),
                                     "season_ppg": player["season_ppg"]},
                "status":           "pending",
            }
            predictions.append(pred_pts)
            log.info(f"  {name:<25} pts={predicted_pts:>5}  line={book_line or 'N/A':>5}  AI={ai_score}/10")

            # ── 3-Pointer prediction (only for shooters) ────────────────────
            season_3pm = player.get("season_3pm", 0.0)
            season_3pa = player.get("season_3pa", 0.0)
            if season_3pm >= MIN_3PM_SEASON:
                feats_3 = get_three_features(
                    player_id      = player["player_id"],
                    season_3pm     = season_3pm,
                    season_3pa     = season_3pa,
                    season_avg_min = player.get("season_avg_min", 32.0),
                    team_id        = player["team_id"],
                    opponent_id    = player["opponent_id"],
                    is_home        = player["is_home"],
                )
                predicted_3pm, exp_3 = predict_three_pm(feats_3)

                odds_3 = match_player_three_odds(name, player["team_abbr"], player["opponent_abbr"], all_odds)
                line_3  = odds_3.get("line")
                edge_3  = round(predicted_3pm - line_3, 1) if line_3 is not None else None

                pred_3 = {
                    "sport":            "nba",
                    "prediction_type":  "three_pointers",
                    "game_date":        player["game_date"],
                    "game_id":          player["game_id"],
                    "pitcher_mlbam_id": player["player_id"],
                    "pitcher_name":     name,
                    "team":             player["team_abbr"],
                    "opponent":         player["opponent_abbr"],
                    "is_home":          player["is_home"],
                    "predicted_ks":     predicted_3pm,
                    "book_line":        line_3,
                    "book_over_odds":   odds_3.get("over_odds"),
                    "book_under_odds":  odds_3.get("under_odds"),
                    "edge":             edge_3,
                    "ai_score":         ai_score,   # reuse points AI score
                    "ai_rationale":     ai_rationale,
                    "features":         {**feats_3, **exp_3,
                                         "game_datetime": player.get("game_datetime", ""),
                                         "season_3pm": season_3pm, "season_3pa": season_3pa},
                    "status":           "pending",
                }
                predictions.append(pred_3)
                log.info(f"  {name:<25} 3PM={predicted_3pm:>4}  line={line_3 or 'N/A':>4}")

        except Exception as e:
            log.error(f"NBA failed for {name}: {e}")
            db.append_log(f"NBA prediction failed for {name}: {e}", level="ERROR", source="predictor")
            errors += 1

    # Rank points predictions and 3PM predictions separately
    pts_preds  = [p for p in predictions if p["prediction_type"] == "points"]
    three_preds = [p for p in predictions if p["prediction_type"] == "three_pointers"]

    pts_preds.sort(key=lambda p: abs(p["edge"]) if p["edge"] is not None else p["predicted_ks"], reverse=True)
    for i, pred in enumerate(pts_preds):
        pred["rank"] = i + 1

    three_preds.sort(key=lambda p: p.get("predicted_ks", 0), reverse=True)
    for i, pred in enumerate(three_preds):
        pred["rank"] = i + 1

    saved = sum(1 for p in predictions if db.save_prediction(p))
    summary = f"NBA predictions done: {saved} saved ({len(pts_preds)} pts + {len(three_preds)} 3PM), {errors} errors — {game_date}"
    log.info(summary)
    db.append_log(summary, source="predictor")
    return predictions


def run_results(game_date=None) -> int:
    db.flush_sync_queue()
    if game_date is None:
        game_date = date_type.today()
    log.info(f"=== NBA Results run for {game_date} ===")
    updated = process_results(game_date)
    db.append_log(f"NBA results done: {updated} updated", source="results")
    return updated


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "predict"
    if cmd == "predict":
        run_predictions()
    elif cmd == "results":
        run_results()
