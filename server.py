"""Personal Garmin Connect MCP server.

Exposes read-only Garmin data (activities, sleep, HRV, Body Battery, training
status, ...) to Claude as a remote MCP connector.

Configuration (environment variables):
  GARMINTOKENS  Token JSON printed by login_local.py (required on first start).
  SIGNING_KEY   Long random string used to sign OAuth tokens (see auth.py).
  LOGIN_PASSWORD  Password you type when Claude connects ("Connexion au navigateur").
  PUBLIC_URL    Public base URL (defaults to Render's RENDER_EXTERNAL_URL).
  REDIS_URL     Optional. If set, refreshed Garmin tokens are saved there so they
                survive restarts (Render Key Value works).
  PORT          Port to listen on (Render sets this).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from typing import Any

import uvicorn
from garminconnect import Garmin
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import PlainTextResponse

import auth

log = logging.getLogger("garmin-mcp")
logging.basicConfig(level=logging.INFO)

PUBLIC_URL = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
if not PUBLIC_URL.startswith("http"):
    raise SystemExit("Set PUBLIC_URL to the server's public https URL.")

REDIS_KEY = "garmin:tokens"
MAX_LIST = 60          # longer lists (per-minute samples etc.) are summarised
MAX_CHARS = 60_000     # hard cap on a tool's JSON output


# --------------------------------------------------------------------------
# Token storage and the Garmin client
# --------------------------------------------------------------------------
def _redis():
    url = os.environ.get("REDIS_URL")
    if not url:
        return None
    import redis

    return redis.Redis.from_url(url, socket_timeout=5)


def _load_tokens() -> str:
    r = _redis()
    if r is not None:
        try:
            saved = r.get(REDIS_KEY)
            if saved:
                log.info("Loaded Garmin tokens from Redis")
                return saved.decode()
        except Exception as e:  # noqa: BLE001
            log.warning("Redis read failed: %s", type(e).__name__)
    tokens = os.environ.get("GARMINTOKENS", "")
    if not tokens:
        raise RuntimeError("No Garmin tokens: set GARMINTOKENS (run login_local.py).")
    return tokens


def _save_tokens(tokens: str) -> None:
    r = _redis()
    if r is None:
        return
    try:
        r.set(REDIS_KEY, tokens)
        log.info("Saved refreshed Garmin tokens to Redis")
    except Exception as e:  # noqa: BLE001
        log.warning("Redis write failed: %s", type(e).__name__)


_lock = threading.Lock()
_client: Garmin | None = None
_last_saved: str | None = None


def garmin() -> Garmin:
    global _client, _last_saved
    with _lock:
        if _client is None:
            g = Garmin()
            g.login(tokenstore=_load_tokens())
            _client = g
            _last_saved = None
        return _client


def _persist_if_changed() -> None:
    global _last_saved
    if _client is None:
        return
    try:
        current = _client.client.dumps()
    except Exception:  # noqa: BLE001
        return
    if current != _last_saved:
        _save_tokens(current)
        _last_saved = current


class GarminError(Exception):
    pass


def raw_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """Run a Garmin API method and return its raw result (raises GarminError)."""
    global _client
    try:
        result = getattr(garmin(), fn_name)(*args, **kwargs)
    except Exception as e:  # noqa: BLE001
        # Drop the client so the next call logs in again from stored tokens.
        _client = None
        name = type(e).__name__
        hint = ""
        if "Authentication" in name or "401" in str(e):
            hint = " Garmin login expired: run login_local.py again and update GARMINTOKENS."
        elif "TooManyRequests" in name or "429" in str(e):
            hint = " Garmin is rate-limiting this server; try again later."
        raise GarminError(f"Error from Garmin ({name}): {str(e)[:300]}{hint}") from e
    _persist_if_changed()
    return result


def call(fn_name: str, *args: Any, **kwargs: Any) -> str:
    """Run a Garmin API method and return slimmed JSON text."""
    try:
        result = raw_call(fn_name, *args, **kwargs)
    except GarminError as e:
        return str(e)
    text = json.dumps(_slim(result), default=str, ensure_ascii=False)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + ' ... [truncated: ask for a shorter date range]'
    return text


def _slim(obj: Any, depth: int = 0) -> Any:
    """Shrink huge per-sample arrays so responses stay readable."""
    if isinstance(obj, dict):
        return {k: _slim(v, depth + 1) for k, v in obj.items() if v not in (None, [], {})}
    if isinstance(obj, list):
        if len(obj) > MAX_LIST and depth > 0:
            return {
                "note": f"{len(obj)} samples, showing every {len(obj) // MAX_LIST + 1}th",
                "samples": [_slim(x, depth + 1) for x in obj[:: len(obj) // MAX_LIST + 1]],
            }
        return [_slim(x, depth + 1) for x in obj]
    return obj


def _day(date: str | None) -> str:
    return date or dt.date.today().isoformat()


def _range(start: str | None, end: str | None, default_days: int = 7) -> tuple[str, str]:
    end_d = dt.date.fromisoformat(end) if end else dt.date.today()
    start_d = dt.date.fromisoformat(start) if start else end_d - dt.timedelta(days=default_days - 1)
    return start_d.isoformat(), end_d.isoformat()


# --------------------------------------------------------------------------
# MCP tools (all read-only)
# --------------------------------------------------------------------------
mcp = MCPServer(
    "Garmin",
    instructions=(
        "Read-only access to the user's Garmin Connect data. Dates are YYYY-MM-DD; "
        "when omitted, tools use today (or the last 7 days for ranges). "
        "Distances are metres, durations seconds, speeds metres/second unless noted."
    ),
    auth_server_provider=auth.SingleUserProvider(PUBLIC_URL),
    auth=AuthSettings(
        issuer_url=PUBLIC_URL,
        resource_server_url=f"{PUBLIC_URL}/mcp",
        validate_token_resource=False,
        client_registration_options=ClientRegistrationOptions(
            enabled=True, valid_scopes=[auth.SCOPE], default_scopes=[auth.SCOPE]),
        required_scopes=[auth.SCOPE],
    ),
)


@mcp.tool()
def daily_summary(date: str | None = None) -> str:
    """Daily totals for one day: steps, calories, resting HR, stress, Body Battery, intensity minutes."""
    return call("get_user_summary", _day(date))


@mcp.tool()
def recent_activities(limit: int = 10, activity_type: str | None = None) -> str:
    """Most recent activities (newest first). activity_type e.g. running, cycling, strength_training."""
    return call("get_activities", 0, max(1, min(limit, 50)), activity_type)


@mcp.tool()
def activities_between(start: str | None = None, end: str | None = None, activity_type: str | None = None) -> str:
    """Activities between two dates (default: last 7 days)."""
    s, e = _range(start, end)
    return call("get_activities_by_date", s, e, activity_type)


@mcp.tool()
def activity_detail(activity_id: str) -> str:
    """Full summary of one activity: pace, HR, power, cadence, training effect, weather etc."""
    return call("get_activity", activity_id)


@mcp.tool()
def activity_splits(activity_id: str) -> str:
    """Lap/split breakdown of one activity."""
    return call("get_activity_splits", activity_id)


TRACK_MAX_CHARS = 300_000
# Columns shown first, under short names; any other metric Garmin sends follows.
TRACK_COLUMNS = {
    "sumDistance": "dist_m",
    "directLatitude": "lat",
    "directLongitude": "lon",
    "directElevation": "elev_m",
    "directHeartRate": "hr",
    "directSpeed": "speed_mps",
    "directGradeAdjustedSpeed": "gap_speed_mps",
    "directDoubleCadence": "cadence_spm",
    "directPower": "power_w",
}


@mcp.tool()
def activity_track(activity_id: str, max_points: int = 1000, include_gps: bool = True,
                   all_metrics: bool = False) -> str:
    """Full second-by-second track of one activity (the whole route, not per-km splits).

    Returns a table: `columns` names each value in a `rows` entry (units in `units`):
    t_s (seconds since start), distance, lat/lon, elevation, HR, speed, grade-adjusted
    speed, cadence and power. all_metrics=True adds every other per-sample metric the
    watch recorded (ground contact time, vertical oscillation, stride length, stamina,
    Body Battery...). max_points (100-10000) is how many samples Garmin returns, evenly
    spread over the activity (the watch records ~1 point/second). If the result is too
    large the tool says which max_points fits. include_gps=False drops lat/lon.
    """
    n = max(100, min(int(max_points), 10_000))
    try:
        d = raw_call("get_activity_details", activity_id, maxchart=n, maxpoly=0)
    except GarminError as e:
        return str(e)

    descriptors = d.get("metricDescriptors") or []
    samples = d.get("activityDetailMetrics") or []
    if not samples:
        return json.dumps({"activity_id": activity_id, "note": "Garmin has no per-sample data for this activity."})

    idx = {x["key"]: x["metricsIndex"] for x in descriptors
           if isinstance(x.get("key"), str) and isinstance(x.get("metricsIndex"), int)}
    units = {x["key"]: (x.get("unit") or {}).get("key") for x in descriptors if isinstance(x.get("key"), str)}

    def present(key: str) -> bool:
        i = idx[key]
        return any(i < len(s.get("metrics") or []) and s["metrics"][i] is not None for s in samples)

    skip = {"directTimestamp", "sumDuration", "sumElapsedDuration", "sumMovingDuration"}
    if not include_gps:
        skip |= {"directLatitude", "directLongitude"}
    keys = [k for k in TRACK_COLUMNS if k in idx and k not in skip and present(k)]
    if all_metrics:
        keys += sorted(k for k in idx if k not in TRACK_COLUMNS and k not in skip
                       and k != "directRunCadence" and present(k))

    def rnd(key: str, v: Any) -> Any:
        if not isinstance(v, float):
            return v
        if key in ("directLatitude", "directLongitude"):
            return round(v, 6)
        v = round(v, 2) if abs(v) < 100 else round(v, 1)
        return int(v) if v.is_integer() else v

    # Time axis: prefer elapsed duration, else wall-clock timestamps.
    t_key = next((k for k in ("sumElapsedDuration", "sumDuration") if k in idx), None)
    ts_i = idx.get("directTimestamp")
    t0 = None
    if ts_i is not None:
        t0 = next((s["metrics"][ts_i] for s in samples
                   if ts_i < len(s.get("metrics") or []) and s["metrics"][ts_i] is not None), None)

    rows = []
    for s in samples:
        m = s.get("metrics") or []

        def get(k: str) -> Any:
            i = idx[k]
            return m[i] if i < len(m) else None

        if t_key and get(t_key) is not None:
            t = round(get(t_key), 1)
        elif t0 is not None and get("directTimestamp") is not None:
            t = round((get("directTimestamp") - t0) / 1000, 1)
        else:
            t = None
        if t is not None and float(t).is_integer():
            t = int(t)
        rows.append([t] + [rnd(k, get(k)) for k in keys])

    columns = ["t_s"] + [TRACK_COLUMNS.get(k, k) for k in keys]
    out = {
        "activity_id": activity_id,
        "start_time_utc": dt.datetime.fromtimestamp(t0 / 1000, dt.timezone.utc).isoformat() if t0 else None,
        "samples_returned": len(rows),
        "total_samples_recorded": d.get("totalMetricsCount"),
        "units": {TRACK_COLUMNS.get(k, k): units.get(k) for k in keys},
        "columns": columns,
        "rows": rows,
    }
    text = json.dumps(out, separators=(",", ":"), default=str, ensure_ascii=False)
    if len(text) > TRACK_MAX_CHARS:
        return (f"Track too large ({len(text)} chars for {len(rows)} points). "
                f"Retry with max_points around {int(len(rows) * TRACK_MAX_CHARS / len(text) * 0.9)}"
                + (" or include_gps=False." if include_gps else "."))
    return text


@mcp.tool()
def activity_hr_zones(activity_id: str) -> str:
    """Time spent in each heart-rate zone during one activity."""
    return call("get_activity_hr_in_timezones", activity_id)


@mcp.tool()
def sleep(date: str | None = None) -> str:
    """Sleep for the night ending on date: score, stages, HRV, respiration, restlessness."""
    return call("get_sleep_data", _day(date))


@mcp.tool()
def hrv(start: str | None = None, end: str | None = None) -> str:
    """Overnight HRV per night over a date range (default: last 7 days), with baseline and status."""
    s, e = _range(start, end)
    return call("get_hrv_data_range", s, e)


@mcp.tool()
def body_battery(start: str | None = None, end: str | None = None) -> str:
    """Body Battery per day over a date range (default: last 7 days)."""
    s, e = _range(start, end)
    return call("get_body_battery", s, e)


@mcp.tool()
def stress(date: str | None = None) -> str:
    """Stress levels across one day."""
    return call("get_stress_data", _day(date))


@mcp.tool()
def heart_rate(date: str | None = None) -> str:
    """Heart rate across one day, with resting/min/max."""
    return call("get_heart_rates", _day(date))


@mcp.tool()
def training_readiness(date: str | None = None) -> str:
    """Training readiness score and its factors (sleep, recovery time, HRV, load) for a day."""
    return call("get_training_readiness", _day(date))


@mcp.tool()
def training_status(date: str | None = None) -> str:
    """Training status, acute/chronic load, load focus and VO2 max for a day."""
    return call("get_training_status", _day(date))


@mcp.tool()
def vo2max_and_fitness(date: str | None = None) -> str:
    """VO2 max and related max metrics for a day."""
    return call("get_max_metrics", _day(date))


@mcp.tool()
def race_predictions() -> str:
    """Current predicted 5K, 10K, half marathon and marathon times."""
    return call("get_race_predictions")


@mcp.tool()
def endurance_score(start: str | None = None, end: str | None = None) -> str:
    """Endurance score over a date range (default: last 4 weeks)."""
    s, e = _range(start, end, default_days=28)
    return call("get_endurance_score", s, e)


@mcp.tool()
def personal_records() -> str:
    """Personal records (fastest 5K, longest run, etc.)."""
    return call("get_personal_record")


@mcp.tool()
def daily_stats_range(start: str | None = None, end: str | None = None) -> str:
    """Per-day resting heart rate over a range (default: last 7 days); good for trends."""
    s, e = _range(start, end)
    return call("get_rhr_daily", s, e)


@mcp.tool()
def sleep_scores_range(start: str | None = None, end: str | None = None) -> str:
    """Sleep score per night over a range (default: last 7 days)."""
    s, e = _range(start, end)
    return call("get_sleep_scores_daily", s, e)


@mcp.tool()
def body_composition(start: str | None = None, end: str | None = None) -> str:
    """Weight and body composition over a range (default: last 30 days)."""
    s, e = _range(start, end, default_days=30)
    return call("get_body_composition", s, e)


# --------------------------------------------------------------------------
# HTTP app
# --------------------------------------------------------------------------
@mcp.custom_route("/", methods=["GET"], include_in_schema=False)
async def health(_: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


@mcp.custom_route("/login", methods=["GET"], include_in_schema=False)
async def login_get(request: Request):
    return await auth.login_get(request)


@mcp.custom_route("/login", methods=["POST"], include_in_schema=False)
async def login_post(request: Request):
    return await auth.login_post(request)


app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    host="0.0.0.0",
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), log_level="info",
                proxy_headers=True, forwarded_allow_ips="*")
