import pytest

import nmapscript
from nmapscript import DEFAULT_SCANS, DEFAULT_TIMEOUT


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (["-T4", "-A", "-v"], DEFAULT_SCANS.INTENSE),
        (["-sn"], DEFAULT_SCANS.PING_SCAN),
        (["-T4", "-F"], DEFAULT_SCANS.QUICK),
        ([], DEFAULT_SCANS.REGULAR),
        (["-F", "-T4"], DEFAULT_SCANS.NO_DEFAULT),  # order matters for the presets
        (["-T4", "-sn"], DEFAULT_SCANS.NO_DEFAULT),
    ],
)
def test_default_scan_detection(flags, expected):
    assert nmapscript.check_if_default_scan(flags) == expected


def test_estimate_for_ping_scan_with_timing():
    assert nmapscript.recommended_timeout(["-T4", "-sn"]) == DEFAULT_TIMEOUT[DEFAULT_SCANS.PING_SCAN]


def test_slow_timing_multiplies():
    assert nmapscript.estimate_timeout(["-T0", "-F"]) == DEFAULT_TIMEOUT[DEFAULT_SCANS.QUICK] * 20


def test_estimate_is_capped(monkeypatch):
    monkeypatch.setattr(nmapscript, "MAX_TIMEOUT", 1000)
    assert nmapscript.estimate_timeout(["-T0", "-p-", "-sU", "-A"]) == 1000


@pytest.mark.parametrize("user_timeout", [-1, 0, -999])
def test_no_user_timeout_uses_recommended(user_timeout):
    assert nmapscript.adjust_timeout(user_timeout, ["-T4", "-F"]) == DEFAULT_TIMEOUT[DEFAULT_SCANS.QUICK]


def test_user_timeout_out_of_range_uses_recommended(caplog):
    assert nmapscript.adjust_timeout(nmapscript.MAX_TIMEOUT + 1, ["-T4", "-F"]) == DEFAULT_TIMEOUT[DEFAULT_SCANS.QUICK]
    assert "out of range" in caplog.text


def test_short_user_timeout_is_kept_with_warning(caplog):
    assert nmapscript.adjust_timeout(1, ["-T4", "-F"]) == 1
    assert "may be too short" in caplog.text


@pytest.mark.parametrize(
    ("targets", "expected"),
    [
        (["127.0.0.1"], nmapscript.MIN_PING_TIMEOUT),
        (["10.0.0.0/24"], 256 * 5),
        (["10.0.0.0/16"], 65536 * 5 if 65536 * 5 <= nmapscript.MAX_TIMEOUT else nmapscript.MAX_TIMEOUT),
        (["10.0.0.0/16", "10.1.0.0/16"], nmapscript.MAX_TIMEOUT),
    ],
)
def test_ping_timeout(targets, expected):
    assert nmapscript.calculate_ping_timeout(targets) == expected
