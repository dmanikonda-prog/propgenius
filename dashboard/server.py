"""
ClaudeBidding — Dashboard API Server
Run locally: uvicorn dashboard.server:app --port 8002 --reload
"""
import os
import sys
import json
import threading
import requests
from datetime import date as date_type, datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Depends, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError, jwk

load_dotenv(Path(__file__).parent.parent / ".env", override=True)

# Add project root to path so mlb/ and db.py are importable
sys.path.insert(0, str(Path(__file__).parent.parent))
import db

app = FastAPI(title="ClaudeBidding Dashboard")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ── Auth ───────────────────────────────────────────────────────────────────────

SUPABASE_URL  = os.environ.get("SUPABASE_URL", "")
SUPABASE_JWT  = os.environ.get("SUPABASE_JWT_SECRET", "")
ADMIN_EMAIL   = "dmanikonda@gmail.com"
CRON_SECRET   = os.environ.get("CRON_SECRET", "")
_bearer       = HTTPBearer(auto_error=False)
_jwks_cache: dict = {}


def _get_jwks() -> list:
    global _jwks_cache
    if _jwks_cache.get("keys"):
        return _jwks_cache["keys"]
    try:
        r = requests.get(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json", timeout=5)
        if r.status_code == 200:
            _jwks_cache = r.json()
            return _jwks_cache.get("keys", [])
    except Exception:
        pass
    return []


def _decode_token(token: str) -> dict:
    keys = _get_jwks()
    if keys:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        alg = header.get("alg", "ES256")
        for key_data in keys:
            if kid and key_data.get("kid") != kid:
                continue
            try:
                pub = jwk.construct(key_data)
                return jwt.decode(token, pub, algorithms=[alg], options={"verify_aud": False})
            except Exception:
                continue
    if SUPABASE_JWT:
        return jwt.decode(token, SUPABASE_JWT, algorithms=["HS256"], options={"verify_aud": False})
    raise JWTError("No valid key")


def _get_email(token: str) -> str:
    payload = _decode_token(token)
    return (payload.get("email") or
            payload.get("user_metadata", {}).get("email") or "")


def get_current_user(creds: HTTPAuthorizationCredentials = Depends(_bearer)) -> str:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        email = _get_email(creds.credentials)
    except JWTError:
        raise HTTPException(401, "Invalid token")
    if email == ADMIN_EMAIL:
        return email
    # Check allowlist
    sb = db._get_client()
    if sb:
        try:
            row = sb.table("allowed_users").select("email").eq("email", email).execute()
            if row.data:
                return email
        except Exception:
            pass
    raise HTTPException(403, "Access denied")


def get_admin_user(email: str = Depends(get_current_user)) -> str:
    if email != ADMIN_EMAIL:
        raise HTTPException(403, "Admin only")
    return email


def _check_cron_or_admin(request: Request, creds: HTTPAuthorizationCredentials = Depends(_bearer)):
    """Allow either a valid cron secret header OR a valid admin JWT."""
    cron_header = request.headers.get("X-Cron-Secret", "")
    if CRON_SECRET and cron_header == CRON_SECRET:
        return "cron"
    if creds:
        try:
            email = _get_email(creds.credentials)
            if email == ADMIN_EMAIL:
                return email
        except Exception:
            pass
    raise HTTPException(403, "Requires admin token or cron secret")


# ── Page routes ────────────────────────────────────────────────────────────────

@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/login")
def login_page():
    return FileResponse(STATIC_DIR / "login.html")

@app.get("/history")
def history_page():
    return FileResponse(STATIC_DIR / "history.html")

@app.get("/accuracy")
def accuracy_page():
    return FileResponse(STATIC_DIR / "accuracy.html")

@app.get("/parameters")
def parameters_page():
    return FileResponse(STATIC_DIR / "parameters.html")


# ── API: Health ────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}


# ── API: Predictions ───────────────────────────────────────────────────────────

@app.get("/api/predictions/today")
def predictions_today(sport: str = "mlb", prediction_type: str = None, user=Depends(get_current_user)):
    today = date_type.today().isoformat()
    top_n = int(db.get_setting("top_n", "10"))
    rows  = db.get_predictions_by_date(today, sport=sport, prediction_type=prediction_type)
    return {
        "date":        today,
        "sport":       sport,
        "top_n":       top_n,
        "predictions": rows[:top_n],
        "total_games": len(rows),
    }


@app.get("/api/predictions/date/{date_str}")
def predictions_by_date(date_str: str, sport: str = "mlb", prediction_type: str = None, user=Depends(get_current_user)):
    top_n = int(db.get_setting("top_n", "10"))
    rows  = db.get_predictions_by_date(date_str, sport=sport, prediction_type=prediction_type)
    return {
        "date":        date_str,
        "sport":       sport,
        "top_n":       top_n,
        "predictions": rows,
    }


@app.get("/api/predictions/history")
def predictions_history(limit: int = 300, sport: str = None,
                        prediction_type: str = None,
                        date_from: str = None, date_to: str = None,
                        user=Depends(get_current_user)):
    rows = db.get_recent_predictions(limit=limit, sport=sport,
                                     prediction_type=prediction_type,
                                     date_from=date_from, date_to=date_to)
    return {"predictions": rows, "count": len(rows)}


# ── API: Accuracy ──────────────────────────────────────────────────────────────

@app.get("/api/accuracy")
def accuracy_stats(sport: str = "mlb", prediction_type: str = None,
                   date_from: str = None, date_to: str = None,
                   user=Depends(get_current_user)):
    return db.get_accuracy_stats(sport=sport, prediction_type=prediction_type,
                                 date_from=date_from, date_to=date_to)


# ── API: Config ────────────────────────────────────────────────────────────────

@app.get("/api/config")
def get_config(user=Depends(get_current_user)):
    return db.get_all_settings()


@app.post("/api/config")
async def update_config(request: Request, admin=Depends(get_admin_user)):
    body = await request.json()
    allowed_keys = {"top_n", "min_ai_score", "season_year"}
    for key, value in body.items():
        if key in allowed_keys:
            db.set_setting(key, str(value))
    db.append_log(f"Config updated: {body}", source="dashboard")
    return {"updated": True, "settings": db.get_all_settings()}


# ── API: Trigger runs ──────────────────────────────────────────────────────────

_run_status = {
    "mlb_predict": "idle", "mlb_results": "idle",
    "nba_predict": "idle", "nba_results": "idle",
    "last_mlb_run": None,  "last_nba_run": None,
    "last_mlb_results": None, "last_nba_results": None,
}
_run_started_at: dict = {}  # key → datetime when "running" was set
_RUN_TIMEOUT_SECS = 20 * 60  # auto-expire stuck "running" after 20 min


def _run_predictions_bg(sport: str, game_date=None):
    try:
        _run_status[f"{sport}_predict"] = "running"
        _run_started_at[f"{sport}_predict"] = datetime.now(timezone.utc)
        if sport == "nba":
            from nba.runner import run_predictions
            preds = run_predictions(game_date=game_date)
        else:
            from mlb.runner import run_predictions
            from mlb.hr_runner import run_hr_predictions
            preds = run_predictions(game_date=game_date)
            hr_preds = run_hr_predictions(game_date=game_date)
            preds = preds + hr_preds
        _run_status[f"{sport}_predict"] = "idle"
        _run_status[f"last_{sport}_run"] = datetime.now(timezone.utc).isoformat()
        _run_status[f"last_{sport}_count"] = len(preds)
    except Exception as e:
        _run_status[f"{sport}_predict"] = f"error: {e}"


def _run_results_bg(sport: str, game_date=None):
    try:
        _run_status[f"{sport}_results"] = "running"
        if sport == "nba":
            from nba.results import process_results
        else:
            from mlb.results import process_results
        n = process_results(game_date=game_date)
        _run_status[f"{sport}_results"] = "idle"
        _run_status[f"last_{sport}_results"] = datetime.now(timezone.utc).isoformat()
    except Exception as e:
        _run_status[f"{sport}_results"] = f"error: {e}"


@app.post("/api/run/predict")
def trigger_predict(request: Request, creds=Depends(_bearer), sport: str = "mlb", date: str = None):
    _check_cron_or_admin(request, creds)
    if _run_status.get(f"{sport}_predict") == "running":
        return {"status": "already_running"}
    game_date = None
    if date:
        try:
            game_date = date_type.fromisoformat(date)
        except ValueError:
            pass
    t = threading.Thread(target=_run_predictions_bg, args=(sport, game_date), daemon=True)
    t.start()
    db.append_log(f"{sport.upper()} prediction run triggered via API for {game_date or 'today'}", source="dashboard")
    return {"status": "started", "date": str(game_date or date_type.today())}


@app.post("/api/run/results")
def trigger_results(request: Request, creds=Depends(_bearer), sport: str = "mlb", date: str = None):
    _check_cron_or_admin(request, creds)
    if _run_status.get(f"{sport}_results") == "running":
        return {"status": "already_running"}
    game_date = None
    if date:
        try:
            game_date = date_type.fromisoformat(date)
        except ValueError:
            pass
    t = threading.Thread(target=_run_results_bg, args=(sport, game_date), daemon=True)
    t.start()
    db.append_log(f"{sport.upper()} results run triggered via API for {game_date or 'today'}", source="dashboard")
    return {"status": "started", "date": str(game_date or date_type.today())}


@app.get("/api/run/status")
def run_status(user=Depends(get_current_user)):
    # Auto-expire any "running" status that has been stuck > 20 min
    now = datetime.now(timezone.utc)
    for key, val in list(_run_status.items()):
        if val == "running":
            started = _run_started_at.get(key)
            if started and (now - started).total_seconds() > _RUN_TIMEOUT_SECS:
                _run_status[key] = "idle"
    return _run_status


@app.post("/api/run/reset")
def reset_run_status(sport: str = "mlb", creds=Depends(_bearer)):
    _run_status[f"{sport}_predict"] = "idle"
    _run_status[f"{sport}_results"] = "idle"
    _run_started_at.pop(f"{sport}_predict", None)
    _run_started_at.pop(f"{sport}_results", None)
    return {"status": "reset", "sport": sport}


# ── API: Logs ──────────────────────────────────────────────────────────────────

@app.get("/api/logs")
def get_logs(source: str = None, limit: int = 100, user=Depends(get_current_user)):
    logs = db.get_recent_logs(source=source, limit=limit)
    return {"logs": logs, "count": len(logs)}


# ── API: Admin — user management ───────────────────────────────────────────────

@app.get("/api/admin/users")
def list_users(admin=Depends(get_admin_user)):
    sb = db._get_client()
    if sb:
        try:
            rows = sb.table("allowed_users").select("*").order("added_at", desc=True).execute()
            return {"users": rows.data}
        except Exception as e:
            raise HTTPException(500, str(e))
    return {"users": []}


@app.post("/api/admin/users")
async def add_user(request: Request, admin=Depends(get_admin_user)):
    body  = await request.json()
    email = body.get("email", "").strip().lower()
    note  = body.get("note", "")
    if not email:
        raise HTTPException(400, "email required")
    sb = db._get_client()
    if sb:
        try:
            sb.table("allowed_users").upsert({
                "email":    email,
                "added_by": admin,
                "note":     note,
            }).execute()
            return {"added": email}
        except Exception as e:
            raise HTTPException(500, str(e))
    raise HTTPException(503, "Supabase not configured")


@app.delete("/api/admin/users/{email}")
def remove_user(email: str, admin=Depends(get_admin_user)):
    sb = db._get_client()
    if sb:
        try:
            sb.table("allowed_users").delete().eq("email", email).execute()
            return {"removed": email}
        except Exception as e:
            raise HTTPException(500, str(e))
    raise HTTPException(503, "Supabase not configured")


# ── Supabase public config (for frontend auth) ─────────────────────────────────

@app.get("/api/supabase-config")
def supabase_config():
    return {
        "url":      os.environ.get("SUPABASE_URL_PUBLIC", SUPABASE_URL),
        "anon_key": os.environ.get("SUPABASE_ANON_KEY", ""),
    }
