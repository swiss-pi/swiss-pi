from datetime import datetime, timedelta, timezone

import pytest

import nmapscript
from conftest import VALID_CONFIG

UTC = timezone.utc


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def sanitized(**changes: object) -> nmapscript.SanitizedConfig:
    base = {
        "scan": True,
        "mode": "interval",
        "interval_seconds": 3600,
        "schedule": [],
        "target": ["127.0.0.1"],
        "flags": [],
        "ping_scan_flags": [],
        "timeout": -1,
    }
    return {**base, **changes}  # type: ignore[return-value]


# ___ next_run_time ___
def test_interval_first_run_is_immediate():
    now = at("2026-12-10T22:00:00")
    assert nmapscript.next_run_time(sanitized(), None, now) == now


def test_interval_next_run():
    last = at("2026-12-10T22:00:00")
    assert nmapscript.next_run_time(sanitized(interval_seconds=60), last, last) == last + timedelta(seconds=60)


def test_interval_overdue_is_in_the_past():
    # scan took longer than the interval -> the next scan starts right away
    last = at("2026-12-10T22:00:00")
    due = nmapscript.next_run_time(sanitized(interval_seconds=60), last, last + timedelta(minutes=10))
    assert due < last + timedelta(minutes=10)


@pytest.mark.parametrize("mode", ["interval", "scheduled"])
def test_clock_going_backwards_does_not_delay_the_next_scan(mode, caplog):
    # Regression: a Pi without RTC that ran a scan with a wrong clock (here: a day ahead)
    # and then got corrected by NTP waited the whole jump before scanning again
    now = at("2026-12-10T12:00:00")
    last = now + timedelta(days=1)
    config = sanitized(mode=mode, interval_seconds=60, schedule=["12:30"])
    due = nmapscript.next_run_time(config, last, now)
    assert due <= now + timedelta(minutes=30)
    assert "clock went backwards" in caplog.text


@pytest.mark.parametrize(
    ("schedule", "after", "expected"),
    [
        (["10:00", "18:00"], "2026-12-10T09:00:00", "2026-12-10T10:00:00"),
        (["10:00", "18:00"], "2026-12-10T10:00:00", "2026-12-10T18:00:00"),  # exactly at a slot -> next slot
        (["10:00", "18:00"], "2026-12-10T19:00:00", "2026-12-11T10:00:00"),
        (["00:00"], "2026-12-31T23:59:59", "2027-01-01T00:00:00"),  # year boundary
        (["23:59"], "2028-02-28T23:59:30", "2028-02-29T23:59:00"),  # leap day
        (["06:00"], "2026-03-29T05:00:00", "2026-03-29T06:00:00"),  # no DST: schedule is UTC
    ],
)
def test_next_scheduled_time(schedule, after, expected):
    assert nmapscript.next_scheduled_time(schedule, at(after)) == at(expected)


def test_scheduled_first_run_waits_for_slot():
    now = at("2026-12-10T09:00:00")
    assert nmapscript.next_run_time(sanitized(mode="scheduled", schedule=["10:00"]), None, now) == at("2026-12-10T10:00:00")


def test_scheduled_slot_missed_during_long_scan_is_caught_up():
    last = at("2026-12-10T10:00:00")
    now = at("2026-12-10T10:20:00")
    due = nmapscript.next_run_time(sanitized(mode="scheduled", schedule=["10:00", "10:05"]), last, now)
    assert due == at("2026-12-10T10:05:00")
    assert due <= now


# ___ wait_until ___
def test_wait_until_returns_immediately_when_due_has_passed(monkeypatch):
    monkeypatch.setattr(nmapscript, "config_fingerprint", lambda: ("never compared",))
    assert nmapscript.wait_until(nmapscript.utc_now() - timedelta(seconds=1), ("x",)) is False


def test_wait_until_detects_config_change(monkeypatch):
    monkeypatch.setattr(nmapscript, "CONFIG_POLL_SECONDS", 0.01)
    monkeypatch.setattr(nmapscript, "config_fingerprint", lambda: ("changed",))
    assert nmapscript.wait_until(nmapscript.utc_now() + timedelta(hours=1), ("original",)) is True


def test_wait_until_stops_on_stop(monkeypatch):
    nmapscript.STOP.set()
    assert nmapscript.wait_until(None, ("x",)) is False


def test_wait_until_returns_after_short_due(monkeypatch):
    monkeypatch.setattr(nmapscript, "config_fingerprint", lambda: ("same",))
    start = nmapscript.utc_now()
    assert nmapscript.wait_until(start + timedelta(seconds=0.2), ("same",)) is False
    assert nmapscript.utc_now() - start < timedelta(seconds=2)


def test_config_fingerprint_changes_when_file_is_rewritten(write_config):
    write_config(VALID_CONFIG)
    before = nmapscript.config_fingerprint()
    write_config({**VALID_CONFIG, "interval_seconds": 60, "padding": "x" * 10})
    assert nmapscript.config_fingerprint() != before


# ___ main loop with a fake clock ___
class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start
        self.waits: list[datetime | None] = []

    def utc_now(self) -> datetime:
        return self.now

    def wait_until(self, due, _fingerprint) -> bool:
        self.waits.append(due)
        if due is None:
            nmapscript.STOP.set()
            return False
        self.now = max(self.now, due)
        return False


@pytest.fixture
def run_main(monkeypatch):
    def run(max_scans: int, clock: FakeClock, scan_duration: timedelta = timedelta(seconds=2)) -> list[datetime]:
        scans: list[datetime] = []

        def fake_cycle(_config) -> bool:
            scans.append(clock.now)
            clock.now += scan_duration
            if len(scans) >= max_scans:
                nmapscript.STOP.set()
            return True

        monkeypatch.setattr(nmapscript, "setup_logging", lambda: None)
        monkeypatch.setattr(nmapscript.signal, "signal", lambda *_: None)
        monkeypatch.setattr(nmapscript.time, "tzset", lambda: None)
        monkeypatch.setenv("TZ", "UTC")
        monkeypatch.setattr(nmapscript, "utc_now", clock.utc_now)
        monkeypatch.setattr(nmapscript, "wait_until", clock.wait_until)
        monkeypatch.setattr(nmapscript, "run_scan_cycle", fake_cycle)
        assert nmapscript.main() == 0
        return scans

    return run


def test_main_with_one_second_interval_rescans_after_the_minimum(write_config, run_main):
    # The exact scenario from the bug report: interval_seconds=1 with a last known good of 3600
    write_config({**VALID_CONFIG, "interval_seconds": 1}, last_known_good={**VALID_CONFIG, "interval_seconds": 3600})
    clock = FakeClock(at("2026-12-10T22:34:37"))
    scans = run_main(3, clock)
    assert scans[1] - scans[0] == timedelta(seconds=nmapscript.MIN_INTERVAL_SECONDS)
    assert scans[2] - scans[1] == timedelta(seconds=nmapscript.MIN_INTERVAL_SECONDS)


def test_main_interval_is_measured_from_scan_start(write_config, run_main):
    write_config({**VALID_CONFIG, "interval_seconds": 600})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    scans = run_main(2, clock, scan_duration=timedelta(seconds=100))
    assert scans[1] - scans[0] == timedelta(seconds=600)


def test_main_scan_longer_than_interval_runs_back_to_back(write_config, run_main):
    write_config({**VALID_CONFIG, "interval_seconds": 60})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    scans = run_main(2, clock, scan_duration=timedelta(minutes=5))
    assert scans[1] - scans[0] == timedelta(minutes=5)


def test_main_disabled_scanning_waits_for_config_change(write_config, run_main):
    write_config({**VALID_CONFIG, "scan": False})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    assert run_main(1, clock) == []
    assert clock.waits == [None]


def test_main_reloads_config_when_it_changes_while_waiting(write_config, monkeypatch, run_main):
    # starts with 3600s, the user lowers it to 60s while the loop waits -> next scan follows the new value
    write_config({**VALID_CONFIG, "interval_seconds": 3600})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    original_wait = clock.wait_until
    changed = []

    def wait_with_change(due, fingerprint):
        if due is not None and not changed:
            changed.append(True)
            write_config({**VALID_CONFIG, "interval_seconds": 60})
            clock.now += timedelta(seconds=5)
            return True
        return original_wait(due, fingerprint)

    clock.wait_until = wait_with_change
    scans = run_main(2, clock)
    assert scans[1] - scans[0] == timedelta(seconds=60)


def test_main_survives_crash_in_scan_cycle(write_config, monkeypatch, run_main, caplog):
    write_config({**VALID_CONFIG, "interval_seconds": 60})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    calls = []

    def exploding(_config):
        calls.append(clock.now)
        if len(calls) >= 2:
            nmapscript.STOP.set()
        raise RuntimeError("boom")

    monkeypatch.setattr(nmapscript, "setup_logging", lambda: None)
    monkeypatch.setattr(nmapscript.signal, "signal", lambda *_: None)
    monkeypatch.setattr(nmapscript.time, "tzset", lambda: None)
    monkeypatch.setattr(nmapscript, "utc_now", clock.utc_now)
    monkeypatch.setattr(nmapscript, "wait_until", clock.wait_until)
    monkeypatch.setattr(nmapscript, "run_scan_cycle", exploding)
    assert nmapscript.main() == 0
    assert len(calls) == 2
    assert "Unexpected error during the scan cycle" in caplog.text


def test_main_run_once_does_not_wait(write_config, monkeypatch, run_main):
    monkeypatch.setattr(nmapscript, "RUN_ONCE", True)
    write_config({**VALID_CONFIG})
    clock = FakeClock(at("2026-12-10T00:00:00"))
    assert len(run_main(99, clock)) == 1
    assert clock.waits == []
