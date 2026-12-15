"""Wall-clock updates for the single dashboard process on Railway."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo


TAIPEI = ZoneInfo("Asia/Taipei")
INTERVAL_MINUTES = 15
Updates = Mapping[str, Callable[[], dict[str, Any]]]


def schedule_times(now: datetime) -> tuple[datetime | None, datetime]:
    """Return the current eligible round and the next wake-up, in Taipei time."""
    local = now.astimezone(TAIPEI)
    opening = local.replace(hour=8, minute=0, second=0, microsecond=0)
    if local < opening:
        # Only the midnight minute belongs to yesterday's final round.
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return (midnight if local < midnight + timedelta(minutes=1) else None), opening
    slot = local.replace(minute=local.minute // INTERVAL_MINUTES * INTERVAL_MINUTES,
                         second=0, microsecond=0)
    return slot, slot + timedelta(minutes=INTERVAL_MINUTES)


def _market_error_code(error: str) -> str:
    """Only log recognized diagnostics, never raw crawler or upstream text."""
    if not isinstance(error, str):
        return "unknown"
    match = re.fullmatch(
        r"(?:sii|otc): (list|detail) (HTTP[0-9]{3}|HTTPError|ValueError|ConnectionError|"
        r"Timeout|ConnectTimeout|ReadTimeout|SSLError|ProxyError|ChunkedEncodingError|RequestException)",
        error,
    )
    if match:
        return f"{match[1]}.{match[2]}"
    if error in ("sii: remaining details deferred", "otc: remaining details deferred"):
        return "detail.deferred"
    return "unknown"


def _log_count(value: Any) -> int | str:
    return value if type(value) is int and value >= 0 else "unknown"


def _log_material_markets(slot: datetime, markets: list[dict[str, Any]]) -> None:
    # Incomplete diagnostics must not interrupt updates to the other pages.
    if not isinstance(markets, list):
        markets = []
    by_market = {
        item["market"]: item for item in markets
        if isinstance(item, dict) and item.get("market") in ("sii", "otc")
    }
    for market in ("sii", "otc"):
        prefix = f"dashboard_scheduler slot={slot.isoformat()} page=material-info market={market}"
        item = by_market.get(market, {})
        errors = item.get("errors")
        if not isinstance(errors, list) or "summary_ok" not in item:
            print(f"{prefix} status=unknown announcements=unknown", flush=True)
            continue
        count = _log_count(item.get("announcement_count"))
        if not item["summary_ok"]:
            status = "failed"
            count = "unknown"
        elif errors:
            status = "partial"
        else:
            status = "empty" if count == 0 else "success"
        codes = dict.fromkeys(_market_error_code(error) for error in errors)
        print(
            f"{prefix} status={status} announcements={count} "
            f"fetched={_log_count(item.get('fetched_details'))} "
            f"reused={_log_count(item.get('reused_details'))} "
            f"pending={_log_count(item.get('pending_details'))} error={','.join(codes) or 'none'}",
            flush=True,
        )


def run_round(updates: Updates, slot: datetime) -> dict[str, str]:
    results = {}
    for page, update in updates.items():
        try:
            payload = update()
            markets = payload.get("market_results", [])
            if payload.get("ok") is not True:
                outcome = "failed"
            elif payload.get("skipped"):
                outcome = "cooldown"
            elif payload.get("degraded"):
                outcome = "partial"
            else:
                outcome = "success"
        except Exception as exc:
            # Upstream exception text and response bodies can contain credentials.
            outcome = f"failed:{type(exc).__name__}"
            markets = getattr(exc, "market_results", [])
        # A cooldown response carries the previous round's counters.
        if page == "material-info" and outcome != "cooldown":
            _log_material_markets(slot, markets)
        results[page] = outcome
        print(f"dashboard_scheduler slot={slot.isoformat()} page={page} result={outcome}", flush=True)
    return results


def load_last_slot(path: Path) -> datetime | None:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        slot = datetime.fromisoformat(state["slot"])
        if slot.tzinfo is None:
            raise ValueError("Missing slot timezone")
        return slot
    except FileNotFoundError:
        return None
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"dashboard_scheduler state_read_error={type(exc).__name__}", flush=True)
        return None


def run_scheduler(
    updates: Updates,
    state_path: Path,
    stop: Event,
    clock: Callable[[], datetime],
) -> None:
    """Run serially, coalescing missed periods into the current slot on restart."""
    last_slot = load_last_slot(state_path)
    print("dashboard_scheduler enabled timezone=Asia/Taipei window=08:00-24:00 interval=15m", flush=True)
    while not stop.is_set():
        now = clock()
        slot, next_slot = schedule_times(now)
        if slot is not None and (last_slot is None or slot > last_slot):
            print(f"dashboard_scheduler start slot={slot.isoformat()}", flush=True)
            results = run_round(updates, slot)
            last_slot = slot
            state = {"slot": slot.isoformat(), "finished_at": clock().isoformat(), "results": results}
            try:
                state_path.parent.mkdir(parents=True, exist_ok=True)
                temp = state_path.with_suffix(".tmp")
                temp.write_text(json.dumps(state), encoding="utf-8")
                temp.replace(state_path)
            except OSError as exc:
                print(f"dashboard_scheduler state_write_error={type(exc).__name__}", flush=True)
            print(f"dashboard_scheduler finished slot={slot.isoformat()}", flush=True)
            # Recalculate from the wall clock so crawl duration never shifts the grid.
            continue
        stop.wait(min(60, (next_slot - now).total_seconds()))
