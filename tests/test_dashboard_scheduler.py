"""Exercise the Railway scheduler using simulated Taipei times and offline update calls."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main as app  # noqa: E402
from dashboard_scheduler import TAIPEI, run_round, run_scheduler, schedule_times  # noqa: E402


def test_daily_grid_from_utc_includes_midnight_and_resumes_at_eight():
    # Starting on a weekend and crossing a year boundary must not alter the grid.
    for start in (datetime(2026, 12, 12, tzinfo=timezone.utc),
                  datetime(2026, 12, 31, tzinfo=timezone.utc)):
        actual = []
        for minute in range(24 * 60):
            instant = start + timedelta(minutes=minute)
            slot, following = schedule_times(instant)
            if instant == slot:
                actual.append(slot)
            assert following > instant
        assert actual == [start + timedelta(minutes=15 * i) for i in range(65)]
        assert actual[0].hour == 8 and actual[-1].hour == 0
        assert schedule_times(actual[-1])[1] == actual[-1] + timedelta(hours=8)


@pytest.mark.parametrize("hhmmss,expected", [
    ("00:00:59", "00:00"), ("00:01:00", None), ("06:34:22", None),
    ("07:59:59", None), ("08:00:00", "08:00"), ("12:37:04", "12:30"),
    ("23:59:59", "23:45"),
])
def test_restart_only_considers_current_slot(hhmmss, expected):
    instant = datetime.fromisoformat("2026-12-14T" + hhmmss).replace(tzinfo=TAIPEI)
    slot, _ = schedule_times(instant)
    assert (slot.strftime("%H:%M") if slot else None) == expected


def test_work_does_not_shift_next_round_or_queue_old_slots(tmp_path):
    now = datetime(2026, 12, 14, 7, 59, 58, tzinfo=TAIPEI)
    starts = []

    class SimulatedStop:
        def is_set(self):
            return len(starts) == 3

        def wait(self, seconds):
            nonlocal now
            assert 0 < seconds <= 60
            now += timedelta(seconds=seconds)

    def update():
        nonlocal now
        starts.append(now.strftime("%H:%M:%S"))
        now += timedelta(minutes=4 if len(starts) == 1 else 31)
        return {"ok": True}

    run_scheduler({"test": update}, tmp_path / "state.json", SimulatedStop(), lambda: now)
    assert starts == ["08:00:00", "08:15:00", "08:46:00"]


def test_railway_worker_runs_all_pages_and_records_failures_without_secrets(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "test")
    monkeypatch.delenv(app.SCHEDULER_ENABLED_ENV, raising=False)
    monkeypatch.setenv(app.DATA_ROOT_ENV, str(tmp_path))
    now = datetime(2026, 12, 14, 9, 31, tzinfo=TAIPEI)
    monkeypatch.setattr(app, "taiwan_now", lambda: now)
    stop = Event()
    calls = []

    def material():
        calls.append("material")
        raise TimeoutError("private-token")

    def monthly():
        calls.append("monthly")
        return {"ok": True, "degraded": True, "source": "private-token"}

    def financial():
        calls.append("financial")
        stop.set()
        return {"ok": True}

    dashboard = SimpleNamespace(
        offline_file=None, update_latest_cache=material,
        update_monthly_revenue_summary_cache=monthly,
        update_financial_report_cache=financial,
    )
    worker = app.start_dashboard_scheduler(dashboard, stop)
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert calls == ["material", "monthly", "financial"]
    path = tmp_path / "raw" / "dashboard_scheduler.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    assert state["slot"] == "2026-12-14T09:30:00+08:00"
    assert state["results"] == {
        "material-info": "failed:TimeoutError", "monthly-revenue": "partial",
        "financial-report": "success",
    }
    assert "private-token" not in capsys.readouterr().out + str(state)

    # Restart in the same slot and verify the first call occurs at the next quarter.
    stop.clear()

    def advance_to_next(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    monkeypatch.setattr(stop, "wait", advance_to_next)
    starts = []

    def resumed_update():
        starts.append(now)
        stop.set()
        return {"ok": True}

    run_scheduler({"test": resumed_update}, path, stop, lambda: now)
    assert starts == [datetime(2026, 12, 14, 9, 45, tzinfo=TAIPEI)]


def test_material_market_logs_distinguish_empty_success_partial_and_cooldown(capsys):
    slot = datetime(2026, 12, 15, 8, 15, tzinfo=TAIPEI)
    empty = dict(market="sii", summary_ok=True, announcement_count=0, errors=[],
                 fetched_details=0, reused_details=0, pending_details=0)
    otc = dict(empty, market="otc", announcement_count=4, fetched_details=1, reused_details=3)
    payload = {"ok": True, "market_results": [empty, otc]}
    updates = {"material-info": lambda: payload, "monthly-revenue": lambda: payload}
    run_round(updates, slot)
    logs = capsys.readouterr().out
    assert logs.count("market=") == 2
    assert "slot=2026-12-15T08:15:00+08:00 page=material-info market=sii status=empty announcements=0" in logs
    assert "market=otc status=success announcements=4 fetched=1 reused=3 pending=0" in logs

    otc.update(errors=["otc: detail Timeout", "private-token"], pending_details=1, reused_details=2)
    payload["degraded"] = True
    run_round(updates, slot)
    logs = capsys.readouterr().out
    assert "market=otc status=partial announcements=4 fetched=1 reused=2 pending=1" in logs
    assert "Timeout" in logs and "private-token" not in logs
    assert "page=material-info result=partial" in logs

    payload["skipped"] = True
    run_round(updates, slot)
    logs = capsys.readouterr().out
    assert "page=material-info result=cooldown" in logs
    assert "announcements=4" not in logs and "Timeout" not in logs


def test_incomplete_market_diagnostics_do_not_stop_other_pages_or_log_raw_values(capsys):
    slot = datetime(2026, 12, 15, 8, 30, tzinfo=TAIPEI)
    markets = [
        {"market": "sii", "summary_ok": True, "announcement_count": "private-token",
         "errors": [], "fetched_details": "private-token"},
        {"market": "otc", "summary_ok": False, "errors": ["otc: list HTTP403"]},
    ]
    results = run_round({
        "material-info": lambda: {"ok": True, "degraded": True, "market_results": markets},
        "financial-report": lambda: {"ok": True},
    }, slot)
    assert results == {"material-info": "partial", "financial-report": "success"}
    logs = capsys.readouterr().out
    assert "private-token" not in logs
    assert "market=otc status=failed announcements=unknown" in logs and "list.HTTP403" in logs


def test_local_offline_and_disabled_servers_do_not_start_worker(monkeypatch):
    monkeypatch.delenv("RAILWAY_SERVICE_ID", raising=False)
    monkeypatch.delenv(app.SCHEDULER_ENABLED_ENV, raising=False)
    server = SimpleNamespace(offline_file=None)
    assert app.start_dashboard_scheduler(server, Event()) is None
    monkeypatch.setenv("RAILWAY_SERVICE_ID", "test")
    monkeypatch.setenv(app.SCHEDULER_ENABLED_ENV, "0")
    assert app.start_dashboard_scheduler(server, Event()) is None
    monkeypatch.setenv(app.SCHEDULER_ENABLED_ENV, "1")
    server.offline_file = Path("offline.json")
    assert app.start_dashboard_scheduler(server, Event()) is None
