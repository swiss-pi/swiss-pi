import pytest

import nmapscript
from conftest import VALID_CONFIG

MIN = nmapscript.MIN_INTERVAL_SECONDS
MAX = nmapscript.MAX_INTERVAL_SECONDS


def config_with(**changes: object) -> dict[str, object]:
    return {**VALID_CONFIG, **changes}


# ___ interval_seconds (the reported bug) ___
@pytest.mark.parametrize(("value", "expected"), [(1, MIN), (0, MIN), (-5, MIN), (MAX + 1, MAX), (10**12, MAX)])
def test_out_of_range_interval_is_clamped_not_replaced_by_last_known_good(write_config, caplog, value, expected):
    # Regression: interval_seconds=1 silently became the last known good 3600s,
    # so the next scan was an hour away instead of a minute
    write_config(config_with(interval_seconds=value), last_known_good=config_with(interval_seconds=3600))
    config = nmapscript.load_config()
    assert config["interval_seconds"] == expected
    assert "out of range" in caplog.text
    assert "wrong format" not in caplog.text


@pytest.mark.parametrize("value", [MIN, MAX, 3600])
def test_interval_in_range_is_kept(write_config, caplog, value):
    write_config(config_with(interval_seconds=value))
    assert nmapscript.load_config()["interval_seconds"] == value
    assert "out of range" not in caplog.text


@pytest.mark.parametrize("value", [True, "60", 60.0, None, [60], {"seconds": 60}])
def test_interval_with_wrong_type_uses_last_known_good(write_config, caplog, value):
    write_config(config_with(interval_seconds=value), last_known_good=config_with(interval_seconds=120))
    assert nmapscript.load_config()["interval_seconds"] == 120
    assert "'interval_seconds' has the wrong format" in caplog.text


def test_interval_wrong_type_and_last_known_good_also_broken_uses_default(write_config):
    write_config(config_with(interval_seconds="x"), last_known_good=config_with(interval_seconds="y"))
    assert nmapscript.load_config()["interval_seconds"] == 3600


# ___ whole file problems ___
def test_missing_user_config_uses_whole_last_known_good(write_config):
    write_config(last_known_good=config_with(interval_seconds=900, target=["10.0.0.1"]))
    config = nmapscript.load_config()
    assert config["interval_seconds"] == 900
    assert config["target"] == ["10.0.0.1"]


@pytest.mark.parametrize("raw", ["{", "", "[1, 2]", '"text"', "null", '{"scan": true,}'])
def test_broken_user_config_uses_last_known_good(write_config, raw):
    write_config(raw_user=raw, last_known_good=config_with(target=["10.0.0.2"]))
    assert nmapscript.load_config()["target"] == ["10.0.0.2"]


def test_non_utf8_user_config_uses_last_known_good(write_config):
    write_config(raw_user=b'{"scan": "\xff\xfe"}', last_known_good=config_with(target=["10.0.0.3"]))
    assert nmapscript.load_config()["target"] == ["10.0.0.3"]


def test_config_with_utf8_bom_is_accepted(write_config):
    # Notepad on Windows writes a BOM; json.load rejects that with plain utf-8
    write_config(raw_user=b"\xef\xbb\xbf" + b'{"scan": true, "target": ["10.9.9.9"]}')
    config = nmapscript.load_config()
    assert config["scan"] is True
    assert config["target"] == ["10.9.9.9"]


def test_both_files_missing_gives_safe_defaults(caplog):
    config = nmapscript.load_config()
    # one summary warning instead of one per entry
    assert "No usable configuration file. Using the defaults" in caplog.text
    assert "No valid value for" not in caplog.text
    assert "is missing in the" not in caplog.text
    assert config["scan"] is False
    assert config["mode"] == "interval"
    assert config["interval_seconds"] == 3600


def test_unknown_keys_are_reported(write_config, caplog):
    write_config(config_with(ping_scan_flags=["-T4"]))  # underscore instead of the real "ping-scan-flags"
    nmapscript.load_config()
    assert "Unknown configuration entry 'ping_scan_flags'" in caplog.text


def test_last_known_good_is_only_read_when_needed(write_config, caplog):
    write_config(config_with())
    nmapscript.load_config()
    assert "Last known good" not in caplog.text


def test_entry_missing_from_user_config_is_taken_from_last_known_good(write_config):
    user = config_with()
    del user["flags"]
    write_config(user, last_known_good=config_with(flags=["-sV"]))
    assert nmapscript.load_config()["flags"] == ["-sV"]


def test_ping_scan_flags_key_with_dash_is_mapped(write_config):
    write_config(config_with(**{"ping-scan-flags": ["-T2", "-A"]}))
    assert nmapscript.load_config()["ping_scan_flags"] == ["-T2"]


# ___ cross-field rules ___
def test_scheduled_mode_without_schedule_falls_back_to_interval(write_config):
    write_config(config_with(mode="scheduled", schedule=[]))
    assert nmapscript.load_config()["mode"] == "interval"


def test_scan_enabled_without_valid_target_is_disabled(write_config):
    write_config(config_with(target=["not-an-ip", "-oN"]), last_known_good=config_with(target=[]))
    assert nmapscript.load_config()["scan"] is False


@pytest.mark.parametrize("mode", ["Interval", "cron", "", 1, None])
def test_invalid_mode_uses_default(write_config, mode):
    write_config(config_with(mode=mode))
    assert nmapscript.load_config()["mode"] == "interval"


@pytest.mark.parametrize("scan", ["true", 1, "yes", None])
def test_scan_must_be_a_real_boolean(write_config, scan):
    write_config(config_with(scan=scan))
    assert nmapscript.load_config()["scan"] is False


# ___ schedule ___
def test_schedule_is_sorted_and_deduplicated_and_invalid_entries_are_skipped(write_config):
    write_config(config_with(mode="scheduled", schedule=["23:00", "07:30", "24:00", "7:30", "07:30", 730, "12:60"]))
    config = nmapscript.load_config()
    assert config["schedule"] == ["07:30", "23:00"]
    assert config["mode"] == "scheduled"


def test_schedule_with_only_invalid_entries_uses_last_known_good(write_config):
    write_config(config_with(mode="scheduled", schedule=["25:00"]), last_known_good=config_with(schedule=["03:00"]))
    assert nmapscript.load_config()["schedule"] == ["03:00"]


# ___ timeout ___
@pytest.mark.parametrize(("value", "expected"), [(-1, -1), (0, 0), (30, 30), (True, -1), (1.5, -1), ("30", -1)])
def test_timeout_validation(write_config, value, expected):
    write_config(config_with(timeout=value), last_known_good=config_with(timeout=-1))
    assert nmapscript.load_config()["timeout"] == expected


# ___ missing entries are reported (not silently replaced) ___
ALL_KEYS = ["scan", "mode", "interval_seconds", "schedule", "target", "flags", "ping-scan-flags", "timeout"]


@pytest.mark.parametrize("key", ALL_KEYS)
def test_missing_entry_in_user_config_is_reported(write_config, caplog, key):
    user = config_with()
    del user[key]
    write_config(user, last_known_good=config_with())
    nmapscript.load_config()
    assert f"Configuration entry '{key}' is missing in the user configuration" in caplog.text
    assert f"Using the last known good value for '{key}'" in caplog.text
    assert "wrong format" not in caplog.text


@pytest.mark.parametrize("key", ALL_KEYS)
def test_missing_entry_in_both_files_reports_both_and_the_default(write_config, caplog, key):
    user = config_with()
    del user[key]
    write_config(user, last_known_good=user)
    nmapscript.load_config()
    assert f"Configuration entry '{key}' is missing in the user configuration" in caplog.text
    assert f"Configuration entry '{key}' is missing in the last known good configuration" in caplog.text
    assert f"No valid value for '{key}'. Using the default" in caplog.text


@pytest.mark.parametrize("key", ALL_KEYS)
def test_missing_entry_in_last_known_good_is_reported_when_user_config_is_missing(write_config, caplog, key):
    last_known_good = config_with()
    del last_known_good[key]
    write_config(last_known_good=last_known_good)
    nmapscript.load_config()
    assert f"Configuration entry '{key}' is missing in the last known good configuration" in caplog.text


def test_missing_mode_is_not_reported_as_wrong_format(write_config, caplog):
    user = config_with()
    del user["mode"]
    write_config(user)
    assert nmapscript.load_config()["mode"] == "interval"
    assert "'mode' is missing" in caplog.text
    assert "wrong format" not in caplog.text


def test_empty_mode_is_reported_as_wrong_format(write_config, caplog):
    write_config(config_with(mode=""))
    nmapscript.load_config()
    assert "'mode' has the wrong format" in caplog.text
    assert "'mode' is missing" not in caplog.text


@pytest.mark.parametrize("missing", ["user", "last_known_good"])
def test_one_config_file_missing_still_gives_a_working_config(write_config, missing):
    if missing == "user":
        write_config(last_known_good=config_with(target=["10.0.0.5"]))
    else:
        write_config(config_with(target=["10.0.0.5"]))
    config = nmapscript.load_config()
    assert config["scan"] is True
    assert config["target"] == ["10.0.0.5"]


def test_both_files_broken_gives_one_warning(write_config, caplog):
    write_config(raw_user="{", last_known_good=[1, 2])
    assert nmapscript.load_config()["scan"] is False
    assert "No usable configuration file. Using the defaults" in caplog.text
    assert "No valid value for" not in caplog.text
