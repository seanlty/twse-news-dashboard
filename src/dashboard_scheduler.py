"""Wall-clock updates for the single dashboard process on Railway."""

from __future__ import annotations

import json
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


def run_round(updates: Updates, slot: datetime) -> dict[str, str]:
    results = {}
    for page, update in updates.items():
        try:
            payload = update()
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
