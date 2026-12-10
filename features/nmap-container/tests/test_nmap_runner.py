import json
import threading
import time
from pathlib import Path

import pytest

import nmapscript
from conftest import HOST_LOCALHOST_PING, HOST_WITH_PORTS, nmap_xml, write_file

# A fake nmap that writes a ping scan with one host for -sn runs and a port scan otherwise
FAKE_NMAP_OK = f"""
ping_xml = {nmap_xml(HOST_LOCALHOST_PING)!r}
scan_xml = {nmap_xml(HOST_WITH_PORTS)!r}
with open(xml_path, "w") as f:
    f.write(ping_xml if args[0] == "-sn" else scan_xml)
"""


def sanitized(**changes: object) -> nmapscript.SanitizedConfig:
    base = {
        "scan": True,
        "mode": "interval",
        "interval_seconds": 60,
        "schedule": [],
        "target": ["127.0.0.1"],
        "flags": ["-T4", "-F"],
        "ping_scan_flags": [],
        "timeout": -1,
    }
    return {**base, **changes}  # type: ignore[return-value]


# ___ run_nmap ___
def test_success(fake_nmap):
    fake_nmap("sys.exit(0)")
    assert nmapscript.run_nmap([], 10, "test") == nmapscript.NmapResult.SUCCESS


def test_failure_logs_stderr(fake_nmap, caplog):
    fake_nmap("sys.stderr.write('Failed to resolve x\\n'); sys.exit(1)")
    assert nmapscript.run_nmap([], 10, "test") == nmapscript.NmapResult.FAILED
    assert "Failed to resolve x" in caplog.text
    assert "exit code 1" in caplog.text


def test_binary_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(nmapscript, "NMAP_BINARY", str(tmp_path / "does-not-exist"))
    assert nmapscript.run_nmap([], 10, "test") == nmapscript.NmapResult.NOT_STARTED


def test_timeout_kills_nmap(fake_nmap):
    fake_nmap("time.sleep(60)")
    start = time.monotonic()
    assert nmapscript.run_nmap([], 1, "test") == nmapscript.NmapResult.TIMEOUT
    assert time.monotonic() - start < 10


def test_nmap_ignoring_sigterm_is_killed(fake_nmap):
    fake_nmap("import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)")
    start = time.monotonic()
    assert nmapscript.run_nmap([], 1, "test") == nmapscript.NmapResult.TIMEOUT
    assert time.monotonic() - start < 10


def test_stop_request_kills_nmap(fake_nmap):
    fake_nmap("time.sleep(60)")
    threading.Timer(0.3, nmapscript.STOP.set).start()
    assert nmapscript.run_nmap([], 600, "test") == nmapscript.NmapResult.STOPPED


def test_huge_output_is_truncated_in_the_log(fake_nmap, caplog):
    fake_nmap("sys.stderr.write('A' * 500_000 + '\\nLAST\\n')")
    nmapscript.run_nmap([], 10, "test")
    assert "LAST" in caplog.text
    assert len(caplog.text) < 200_000


def test_nmap_runs_in_utc(fake_nmap, caplog):
    fake_nmap("import os\nsys.stderr.write('TZ=' + os.environ.get('TZ', ''))")
    nmapscript.run_nmap([], 10, "test")
    assert "TZ=UTC" in caplog.text


# ___ helpers ___
def test_split_by_ip_version():
    assert nmapscript.split_by_ip_version(["10.0.0.1", "::1", "10.0.0.0/24"]) == {4: ["10.0.0.1", "10.0.0.0/24"], 6: ["::1"]}


def test_get_active_hosts_skips_down_and_invalid():
    from lxml import etree

    root = etree.fromstring(
        "<nmaprun>"
        '<host><status state="up"/><address addr="10.0.0.1" addrtype="ipv4"/></host>'
        '<host><status state="down"/><address addr="10.0.0.2" addrtype="ipv4"/></host>'
        '<host><status state="up"/><address addr="-oN /x" addrtype="ipv4"/></host>'
        '<host><address addr="10.0.0.4" addrtype="ipv4"/></host>'
        "</nmaprun>"
    )
    assert nmapscript.get_active_hosts(root) == ["10.0.0.1"]


def test_prepare_work_directory_removes_old_results(tmp_path):
    work = Path(nmapscript.SCAN_WORK_DIRECTORY)
    write_file(work / "scan_00001.xml", "old")
    write_file(work / "notes.txt", "keep")
    nmapscript.prepare_work_directory()
    assert sorted(p.name for p in work.iterdir()) == ["notes.txt"]


# ___ whole cycle ___
def test_scan_cycle_end_to_end(fake_nmap):
    fake_nmap(FAKE_NMAP_OK)
    assert nmapscript.run_scan_cycle(sanitized()) is True
    [event_file] = Path(nmapscript.SCAN_OUTPUT_DIRECTORY).glob("*.json")
    event = json.loads(event_file.read_text())
    assert event["payload"]["open_ports"] == [22, 80]


def test_scan_cycle_passes_arguments_safely(fake_nmap, tmp_path):
    record = tmp_path / "calls.jsonl"
    fake_nmap(
        f"with open({str(record)!r}, 'a') as r: r.write(__import__('json').dumps(args) + '\\n')\n" + FAKE_NMAP_OK
    )
    nmapscript.run_scan_cycle(sanitized(flags=["-T4", "-p", "22,80"], ping_scan_flags=["-T2"]))
    ping_call, scan_call = [json.loads(line) for line in record.read_text().splitlines()]
    assert ping_call[0] == "-sn" and ping_call[-2:] == ["-T2", "127.0.0.1"]
    assert scan_call[-4:] == ["-T4", "-p", "22,80", "127.0.0.1"]


def test_scan_cycle_ipv6_uses_dash_6(fake_nmap, tmp_path):
    record = tmp_path / "calls.jsonl"
    fake_nmap(
        f"with open({str(record)!r}, 'a') as r: r.write(__import__('json').dumps(args) + '\\n')\n"
        "with open(xml_path, 'w') as f: f.write(" + repr(nmap_xml(HOST_LOCALHOST_PING.replace(
            '<address addr="127.0.0.1" addrtype="ipv4"/>', '<address addr="::1" addrtype="ipv6"/>'
        ))) + ")\n"
    )
    nmapscript.run_scan_cycle(sanitized(target=["::1"]))
    calls = [json.loads(line) for line in record.read_text().splitlines()]
    assert all("-6" in call for call in calls)


def test_scan_cycle_no_devices_up(fake_nmap):
    fake_nmap(f"open(xml_path, 'w').write({nmap_xml('')!r})")
    assert nmapscript.run_scan_cycle(sanitized()) is True
    assert list(Path(nmapscript.SCAN_OUTPUT_DIRECTORY).glob("*.json")) == []


def test_scan_cycle_ping_scan_fails(fake_nmap, caplog):
    fake_nmap("sys.exit(1)")
    assert nmapscript.run_scan_cycle(sanitized()) is False
    assert "No ping scan succeeded" in caplog.text


def test_scan_cycle_ping_scan_writes_no_xml(fake_nmap):
    fake_nmap("sys.exit(0)")
    assert nmapscript.run_scan_cycle(sanitized()) is False


def test_scan_cycle_device_scan_fails_is_reported(fake_nmap):
    fake_nmap(f"""
if args[0] == "-sn":
    open(xml_path, "w").write({nmap_xml(HOST_LOCALHOST_PING)!r})
else:
    sys.exit(2)
""")
    assert nmapscript.run_scan_cycle(sanitized()) is False


def test_scan_cycle_work_directory_unusable(monkeypatch, tmp_path):
    blocker = write_file(tmp_path / "work-file", "x")
    monkeypatch.setattr(nmapscript, "SCAN_WORK_DIRECTORY", blocker)
    assert nmapscript.run_scan_cycle(sanitized()) is False


@pytest.mark.parametrize("stop_before", [True])
def test_scan_devices_respects_stop(stop_before, fake_nmap):
    fake_nmap("sys.exit(0)")
    nmapscript.STOP.set()
    assert nmapscript.scan_devices(["10.0.0.1", "10.0.0.2"], [], 5) == []
