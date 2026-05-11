"""
ClaudeBidding — Daily scheduler daemon
Runs predictions at 9:30 AM CST and results at 10:30 PM CST automatically.

Start:  python scheduler.py
Stop:   Ctrl+C
"""
import schedule
import time
import logging
import sys
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env", override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[
        logging.FileHandler("scheduler.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger(__name__)


def job_mlb_predict():
    log.info("=== MLB scheduled prediction run starting ===")
    try:
        from mlb.runner import run_predictions
        preds = run_predictions()
        log.info(f"MLB prediction run complete: {len(preds)} predictions saved")
    except Exception as e:
        log.error(f"MLB prediction run failed: {e}")


def job_mlb_results():
    log.info("=== MLB scheduled results run starting ===")
    try:
        from mlb.runner import run_results
        n = run_results()
        log.info(f"MLB results run complete: {n} predictions updated")
    except Exception as e:
        log.error(f"MLB results run failed: {e}")


def job_nba_predict():
    log.info("=== NBA scheduled prediction run starting ===")
    try:
        from nba.runner import run_predictions
        preds = run_predictions()
        log.info(f"NBA prediction run complete: {len(preds)} predictions saved")
    except Exception as e:
        log.error(f"NBA prediction run failed: {e}")


def job_nba_results():
    log.info("=== NBA scheduled results run starting ===")
    try:
        from nba.runner import run_results
        n = run_results()
        log.info(f"NBA results run complete: {n} predictions updated")
    except Exception as e:
        log.error(f"NBA results run failed: {e}")


# 9:30 AM CST — both sports predict
schedule.every().day.at("09:30").do(job_mlb_predict)
schedule.every().day.at("09:30").do(job_nba_predict)

# 10:30 PM CST — both sports fetch results
schedule.every().day.at("22:30").do(job_mlb_results)
schedule.every().day.at("22:30").do(job_nba_results)

log.info("ClaudeBidding scheduler started")
log.info("  MLB + NBA Predictions : 9:30 AM CST daily")
log.info("  MLB + NBA Results     : 10:30 PM CST daily")
log.info("Press Ctrl+C to stop")

# Run predictions immediately on first start if between 9:30 AM and 10 PM CST
from datetime import datetime
now = datetime.now()
if 9 <= now.hour < 22:
    log.info("Running initial prediction jobs on startup...")
    job_mlb_predict()
    job_nba_predict()

while True:
    schedule.run_pending()
    time.sleep(30)
