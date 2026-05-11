"""
Database abstraction layer.
Uses Supabase when SUPABASE_URL is set, falls back to local JSON files.
Offline sync queue: failed writes are queued in sync_queue.jsonl and
replayed on the next successful connection.
"""
import os, json, logging
from pathlib import Path
from datetime import datetime, timezone, timedelta

log = logging.getLogger(__name__)

_client = None
SYNC_QUEUE = Path(__file__).parent / "sync_queue.jsonl"


def _get_client():
    global _client
    if _client is not None:
        return _client
    url = os.environ.get("SUPABASE_URL", "")
    key = os.environ.get("SUPABASE_KEY", "")
    if not url or not key:
        print("[db] No SUPABASE_URL/SUPABASE_KEY — using local fallback", flush=True)
        return None
    try:
        from supabase import create_client
        _client = create_client(url, key)
        return _client
    except Exception as e:
        print(f"[db] Supabase init failed: {e}", flush=True)
        return None


# ── Offline sync queue ─────────────────────────────────────────────────────────

def _queue_pending(table: str, op: str, data: dict):
    try:
        entry = json.dumps({"table": table, "op": op, "data": data})
        with open(SYNC_QUEUE, "a", encoding="utf-8") as f:
            f.write(entry + "\n")
    except Exception as e:
        log.debug(f"Could not write to sync queue: {e}")


def flush_sync_queue() -> int:
    if not SYNC_QUEUE.exists():
        return 0
    sb = _get_client()
    if not sb:
        return 0

    lines = [l for l in SYNC_QUEUE.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        SYNC_QUEUE.unlink(missing_ok=True)
        return 0

    failed, flushed = [], 0
    for line in lines:
        try:
            item = json.loads(line)
            if item["op"] == "upsert":
                sb.table(item["table"]).upsert(item["data"]).execute()
            else:
                sb.table(item["table"]).insert(item["data"]).execute()
            flushed += 1
        except Exception as e:
            log.debug(f"Queue flush still failing for {item.get('table')}: {e}")
            failed.append(line)

    if failed:
        SYNC_QUEUE.write_text("\n".join(failed) + "\n", encoding="utf-8")
    else:
        SYNC_QUEUE.unlink(missing_ok=True)

    if flushed:
        log.info(f"[sync] Flushed {flushed} pending write(s) to Supabase")
    return flushed


# ── Predictions ────────────────────────────────────────────────────────────────

_LOCAL_PREDICTIONS = Path(__file__).parent / "predictions_cache.json"


def save_prediction(pred: dict) -> bool:
    """Upsert a prediction row. Returns True on success."""
    sport = pred.get("sport", "mlb")
    # Default prediction_type based on sport if not provided
    default_type = "strikeouts" if sport == "mlb" else "points"
    row = {
        "sport":             sport,
        "prediction_type":   pred.get("prediction_type", default_type),
        "game_date":         pred.get("game_date"),
        "game_id":           pred.get("game_id"),
        "pitcher_mlbam_id":  pred.get("pitcher_mlbam_id"),
        "pitcher_name":      pred.get("pitcher_name"),
        "team":              pred.get("team"),
        "opponent":          pred.get("opponent"),
        "is_home":           pred.get("is_home", False),
        "predicted_ks":      pred.get("predicted_ks"),
        "book_line":         pred.get("book_line"),
        "book_over_odds":    pred.get("book_over_odds"),
        "book_under_odds":   pred.get("book_under_odds"),
        "edge":              pred.get("edge"),
        "rank":              pred.get("rank"),
        "ai_score":          pred.get("ai_score"),
        "ai_rationale":      pred.get("ai_rationale"),
        "features":          pred.get("features", {}),
        "status":            pred.get("status", "pending"),
    }
    sb = _get_client()
    if sb:
        try:
            sb.table("predictions").upsert(
                row,
                on_conflict="game_id,pitcher_mlbam_id,prediction_type"
            ).execute()
            return True
        except Exception as e:
            log.warning(f"DB save_prediction failed — queuing: {e}")
            _queue_pending("predictions", "upsert", row)

    # local fallback
    _append_local_prediction(row)
    return False


def delete_predictions_for_date(date_str: str, sport: str, prediction_type: str = None) -> int:
    """Delete predictions for a given date+sport (optionally filtered by prediction_type)."""
    sb = _get_client()
    if sb:
        try:
            q = (
                sb.table("predictions")
                .delete()
                .eq("game_date", date_str)
                .eq("sport", sport)
            )
            if prediction_type:
                q = q.eq("prediction_type", prediction_type)
            result = q.execute()
            deleted = len(result.data) if result.data else 0
            label = prediction_type or sport
            log.info(f"Deleted {deleted} {label} predictions for {date_str}")
            return deleted
        except Exception as e:
            log.warning(f"DB delete_predictions_for_date failed: {e}")
    return 0


def _append_local_prediction(row: dict):
    data = []
    if _LOCAL_PREDICTIONS.exists():
        try:
            data = json.loads(_LOCAL_PREDICTIONS.read_text())
        except Exception:
            pass
    # replace if same game_id + pitcher_mlbam_id + prediction_type
    key = (row.get("game_id"), row.get("pitcher_mlbam_id"), row.get("prediction_type"))
    data = [p for p in data if (p.get("game_id"), p.get("pitcher_mlbam_id"), p.get("prediction_type")) != key]
    data.append(row)
    _LOCAL_PREDICTIONS.write_text(json.dumps(data, indent=2, default=str))


def get_predictions_by_date(date_str: str, sport: str = "mlb", prediction_type: str = None) -> list:
    sb = _get_client()
    if sb:
        try:
            q = sb.table("predictions").select("*").eq("game_date", date_str)
            if sport:
                q = q.eq("sport", sport)
            if prediction_type:
                q = q.eq("prediction_type", prediction_type)
            return q.order("rank").execute().data
        except Exception as e:
            log.warning(f"DB get_predictions_by_date failed: {e}")
    # local fallback
    if _LOCAL_PREDICTIONS.exists():
        try:
            data = json.loads(_LOCAL_PREDICTIONS.read_text())
            result = [p for p in data if p.get("game_date") == date_str]
            if sport:
                result = [p for p in result if p.get("sport", "mlb") == sport]
            return result
        except Exception:
            pass
    return []


def get_recent_predictions(limit: int = 200, sport: str = None,
                           prediction_type: str = None,
                           date_from: str = None, date_to: str = None) -> list:
    """Get recent predictions ordered by date desc, rank asc."""
    sb = _get_client()
    if sb:
        try:
            q = sb.table("predictions").select("*").order("game_date", desc=True).order("rank")
            if sport:
                q = q.eq("sport", sport)
            if prediction_type:
                q = q.eq("prediction_type", prediction_type)
            if date_from:
                q = q.gte("game_date", date_from)
            if date_to:
                q = q.lte("game_date", date_to)
            return q.limit(limit).execute().data
        except Exception as e:
            if sport and "does not exist" in str(e):
                try:
                    return sb.table("predictions").select("*").order("game_date", desc=True).order("rank").limit(limit).execute().data
                except Exception:
                    pass
            log.warning(f"DB get_recent_predictions failed: {e}")
    if _LOCAL_PREDICTIONS.exists():
        try:
            data = json.loads(_LOCAL_PREDICTIONS.read_text())
            if sport:
                data = [p for p in data if p.get("sport", "mlb") == sport]
            if prediction_type:
                data = [p for p in data if p.get("prediction_type") == prediction_type]
            if date_from:
                data = [p for p in data if (p.get("game_date") or "") >= date_from]
            if date_to:
                data = [p for p in data if (p.get("game_date") or "") <= date_to]
            return sorted(data, key=lambda p: (p.get("game_date", ""), p.get("rank", 99)), reverse=True)[:limit]
        except Exception:
            pass
    return []


def update_prediction_result(pred_id: str, actual_ks: int, abs_error: float, over_under_result: str):
    """Update a prediction with post-game actuals."""
    updates = {
        "actual_ks":          actual_ks,
        "abs_error":          abs_error,
        "over_under_result":  over_under_result,
        "status":             "final",
    }
    sb = _get_client()
    if sb:
        try:
            sb.table("predictions").update(updates).eq("id", pred_id).execute()
            return
        except Exception as e:
            log.warning(f"DB update_prediction_result failed: {e}")
            _queue_pending("predictions", "upsert", {"id": pred_id, **updates})

    # local fallback
    if _LOCAL_PREDICTIONS.exists():
        try:
            data = json.loads(_LOCAL_PREDICTIONS.read_text())
            for p in data:
                if p.get("id") == pred_id:
                    p.update(updates)
            _LOCAL_PREDICTIONS.write_text(json.dumps(data, indent=2, default=str))
        except Exception:
            pass


def get_accuracy_stats(sport: str = "mlb", prediction_type: str = None,
                       date_from: str = None, date_to: str = None) -> dict:
    """Compute accuracy metrics from finalized predictions."""
    sb = _get_client()
    rows = []
    if sb:
        try:
            q = (sb.table("predictions")
                      .select("predicted_ks,actual_ks,abs_error,over_under_result,book_line,ai_score,game_date,pitcher_name,edge,prediction_type")
                      .eq("status", "final"))
            if sport:
                q = q.eq("sport", sport)
            if prediction_type:
                q = q.eq("prediction_type", prediction_type)
            if date_from:
                q = q.gte("game_date", date_from)
            if date_to:
                q = q.lte("game_date", date_to)
            rows = q.order("game_date", desc=True).limit(500).execute().data
        except Exception as e:
            if sport and "does not exist" in str(e):
                try:
                    rows = (sb.table("predictions")
                              .select("predicted_ks,actual_ks,abs_error,over_under_result,book_line,ai_score,game_date,pitcher_name,edge,prediction_type")
                              .eq("status", "final")
                              .order("game_date", desc=True).limit(500).execute().data)
                except Exception:
                    pass
            else:
                log.warning(f"DB get_accuracy_stats failed: {e}")

    if not rows and _LOCAL_PREDICTIONS.exists():
        try:
            data = json.loads(_LOCAL_PREDICTIONS.read_text())
            rows = [p for p in data if p.get("status") == "final"]
            if sport:
                rows = [p for p in rows if p.get("sport", "mlb") == sport]
            if prediction_type:
                rows = [p for p in rows if p.get("prediction_type") == prediction_type]
            if date_from:
                rows = [p for p in rows if (p.get("game_date") or "") >= date_from]
            if date_to:
                rows = [p for p in rows if (p.get("game_date") or "") <= date_to]
        except Exception:
            pass

    if not rows:
        return {"total": 0, "with_results": 0}

    with_results = [r for r in rows if r.get("actual_ks") is not None]
    with_line    = [r for r in with_results if r.get("book_line") is not None]
    correct_dir  = [r for r in with_line if r.get("over_under_result") in ("over", "under")]

    mae = None
    if with_results:
        errors = [r["abs_error"] for r in with_results if r.get("abs_error") is not None]
        mae = round(sum(errors) / len(errors), 2) if errors else None

    # Won/Lost: actual > predicted = Won, actual < predicted = Lost
    won  = sum(1 for r in with_results if r.get("actual_ks") is not None and r.get("predicted_ks") is not None and r["actual_ks"] > r["predicted_ks"])
    lost = sum(1 for r in with_results if r.get("actual_ks") is not None and r.get("predicted_ks") is not None and r["actual_ks"] < r["predicted_ks"])

    return {
        "total":          len(rows),
        "with_results":   len(with_results),
        "with_book_line": len(with_line),
        "mae":            mae,
        "won":            won,
        "lost":           lost,
        "win_pct":        round(won / (won + lost) * 100, 1) if (won + lost) > 0 else None,
        "recent":         with_results,
    }


# ── App Settings ───────────────────────────────────────────────────────────────

_LOCAL_SETTINGS = Path(__file__).parent / "app_settings.json"
_DEFAULT_SETTINGS = {
    "top_n": "10",
    "min_ai_score": "6",
    "season_year": "2026",
    "model_version": "v1-weighted",
}


def get_setting(key: str, default: str = None) -> str:
    sb = _get_client()
    if sb:
        try:
            row = sb.table("app_settings").select("value").eq("key", key).execute()
            if row.data:
                return row.data[0]["value"]
        except Exception as e:
            log.debug(f"DB get_setting({key}) failed: {e}")
    # local fallback
    if _LOCAL_SETTINGS.exists():
        try:
            data = json.loads(_LOCAL_SETTINGS.read_text())
            if key in data:
                return data[key]
        except Exception:
            pass
    return _DEFAULT_SETTINGS.get(key, default)


def set_setting(key: str, value: str):
    row = {"key": key, "value": value, "updated_at": datetime.now(timezone.utc).isoformat()}
    sb = _get_client()
    if sb:
        try:
            sb.table("app_settings").upsert(row).execute()
            return
        except Exception as e:
            log.warning(f"DB set_setting({key}) failed: {e}")

    data = {}
    if _LOCAL_SETTINGS.exists():
        try:
            data = json.loads(_LOCAL_SETTINGS.read_text())
        except Exception:
            pass
    data[key] = value
    _LOCAL_SETTINGS.write_text(json.dumps(data, indent=2))


def get_all_settings() -> dict:
    sb = _get_client()
    if sb:
        try:
            rows = sb.table("app_settings").select("key,value").execute()
            return {r["key"]: r["value"] for r in rows.data}
        except Exception as e:
            log.debug(f"DB get_all_settings failed: {e}")
    if _LOCAL_SETTINGS.exists():
        try:
            return json.loads(_LOCAL_SETTINGS.read_text())
        except Exception:
            pass
    return dict(_DEFAULT_SETTINGS)


# ── Feature Cache ──────────────────────────────────────────────────────────────

def get_feature_cache(cache_key: str):
    """Returns cached data dict or None if missing/expired."""
    sb = _get_client()
    if sb:
        try:
            row = (sb.table("feature_cache")
                   .select("cache_data,expires_at")
                   .eq("cache_key", cache_key)
                   .execute())
            if row.data:
                entry = row.data[0]
                exp = entry.get("expires_at")
                if exp:
                    exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                    if datetime.now(timezone.utc) > exp_dt:
                        return None
                return entry["cache_data"]
        except Exception as e:
            log.debug(f"DB get_feature_cache({cache_key}) failed: {e}")
    return None


def set_feature_cache(cache_key: str, data: dict, ttl_hours: int = 24):
    expires = (datetime.now(timezone.utc) + timedelta(hours=ttl_hours)).isoformat()
    row = {
        "cache_key":  cache_key,
        "cache_data": data,
        "cached_at":  datetime.now(timezone.utc).isoformat(),
        "expires_at": expires,
    }
    sb = _get_client()
    if sb:
        try:
            sb.table("feature_cache").upsert(row).execute()
            return
        except Exception as e:
            log.debug(f"DB set_feature_cache({cache_key}) failed: {e}")


# ── App Log ────────────────────────────────────────────────────────────────────

def append_log(message: str, level: str = "INFO", source: str = "predictor"):
    sb = _get_client()
    if not sb:
        return
    try:
        sb.table("app_log").insert({
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "level":     level,
            "message":   message,
            "source":    source,
        }).execute()
    except Exception as e:
        log.debug(f"DB append_log failed: {e}")


def get_recent_logs(source: str = None, limit: int = 200) -> list:
    sb = _get_client()
    if sb:
        try:
            q = sb.table("app_log").select("logged_at,level,message,source")
            if source:
                q = q.eq("source", source)
            rows = q.order("logged_at", desc=True).limit(limit).execute()
            return rows.data
        except Exception as e:
            log.warning(f"DB get_recent_logs failed: {e}")
    return []
