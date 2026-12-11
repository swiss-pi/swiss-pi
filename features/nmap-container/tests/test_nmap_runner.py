import json
import threading
import time
from pathlib import Path

import pytest

import nmapscript
from conftest import HOST_LOCALHOST_PING, HOST_WITH_PORTS, REAL_GET_LOCAL_NETWORKS, nmap_xml, write_file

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


def output_events() -> list[dict]:
    return [json.loads(p.read_text()) for p in Path(nmapscript.SCAN_OUTPUT_DIRECTORY).glob("*.json")]


def test_scan_cycle_no_devices_up_writes_error_event(fake_nmap):
    fake_nmap(f"open(xml_path, 'w').write({nmap_xml('')!r})")
    assert nmapscript.run_scan_cycle(sanitized()) is True
    [event] = output_events()
    assert event["error"] == {"has_error": True, "message": "No active hosts found", "raw_log": "127.0.0.1"}
    assert event["payload"] == {}
    assert event["metadata"]["tool"] == "nmap"


# ___ targets that don't exist on a local interface ___
def test_scan_cycle_skips_nonexistent_subnet(fake_nmap, tmp_path, caplog):
    record = tmp_path / "calls.jsonl"
    fake_nmap(
        f"with open({str(record)!r}, 'a') as r: r.write(__import__('json').dumps(args) + '\\n')\n" + FAKE_NMAP_OK
    )
    nmapscript.run_scan_cycle(sanitized(target=["192.168.77.0/24", "127.0.0.1"]))
    ping_call = json.loads(record.read_text().splitlines()[0])
    assert "192.168.77.0/24" not in ping_call
    assert ping_call[-1] == "127.0.0.1"
    assert "'192.168.77.0/24' skipped: the subnet does not exist" in caplog.text


def test_scan_cycle_without_existing_target_does_not_start_nmap(fake_nmap, tmp_path, caplog):
    marker = tmp_path / "nmap-was-called"
    fake_nmap(f"open({str(marker)!r}, 'w').close()")
    assert nmapscript.run_scan_cycle(sanitized(target=["192.168.77.0/24", "fd00::/120"])) is False
    assert not marker.exists()
    [event] = output_events()
    assert event["error"]["has_error"] is True
    assert "none of the targets exists" in event["error"]["message"]
    assert event["error"]["raw_log"] == "192.168.77.0/24, fd00::/120"


@pytest.mark.parametrize(
    ("target", "exists"),
    [("10.1.2.3", True), ("10.0.0.0/16", True), ("10.0.0.0/7", True), ("11.0.0.1", False), ("::1", True), ("::2", False)],
)
def test_filter_existing_targets(target, exists):
    assert nmapscript.filter_existing_targets([target]) == ([target] if exists else [])


def test_unknown_local_networks_do_not_block_the_scan(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(nmapscript, "get_local_networks", REAL_GET_LOCAL_NETWORKS)
    monkeypatch.setattr(nmapscript, "IP_BINARY", str(tmp_path / "no-ip-binary"))
    assert nmapscript.filter_existing_targets(["192.168.77.0/24"]) == ["192.168.77.0/24"]
    assert "Local networks could not be determined" in caplog.text


def test_get_local_networks_parses_ip_output(monkeypatch, tmp_path):
    fake_ip = tmp_path / "fake-ip"
    fake_ip.write_text(
        "#!/bin/sh\n"
        "echo '1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever'\n"
        "echo '1: lo    inet6 ::1/128 scope host noprefixroute \\       valid_lft forever'\n"
        "echo '2: eth0    inet 192.168.0.117/24 brd 192.168.0.255 scope global eth0\\       valid_lft 1sec'\n"
        "echo '2: eth0    inet6 fe80::f4a8:5bba:6043:feaf/64 scope link \\       valid_lft forever'\n"
    )
    fake_ip.chmod(0o755)
    monkeypatch.setattr(nmapscript, "IP_BINARY", str(fake_ip))
    assert [str(n) for n in REAL_GET_LOCAL_NETWORKS()] == ["127.0.0.0/8", "::1/128", "192.168.0.0/24", "fe80::/64"]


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
