import json
import os
from pathlib import Path

import pytest

import nmapscript
from conftest import HOST_LOCALHOST_PING, HOST_WITH_PORTS, nmap_xml, write_file


def events_in(directory: Path) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(directory.glob("*.json"))]


def test_full_host_is_converted(tmp_path):
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_WITH_PORTS))
    assert nmapscript.handle_xml(path, str(tmp_path / "out")) is True
    [event] = events_in(tmp_path / "out")
    assert event["error"]["has_error"] is False
    assert event["network"]["destination_ip"] == "127.0.0.1"
    assert event["metadata"]["timestamp"] == "2026-12-10T22:36:52Z"
    payload = event["payload"]
    assert payload["open_ports"] == [22, 80]
    assert payload["ports"][0]["service"]["cpe"] == ["cpe:/a:igor_sysoev:nginx"]
    assert payload["extraports"][0]["count"] == 98
    assert payload["scan"]["finished"] is True
    assert payload["scan"]["scan_info"][0]["number_of_services"] == 100


def test_root_ping_scan_of_localhost_is_not_flagged_as_cut_off(tmp_path, caplog):
    # Regression: as root nmap omits <times> for 127.0.0.1 (localhost-response). The log showed
    # "Invalid host entry: entry is incomplete (cut off)" for a perfectly complete scan
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_LOCALHOST_PING))
    assert nmapscript.handle_xml(path, str(tmp_path / "out")) is True
    [event] = events_in(tmp_path / "out")
    assert event["error"]["has_error"] is False
    assert "cut off" not in caplog.text


def test_truncated_file_recovers_complete_hosts_and_flags_the_cut_one(tmp_path):
    second = HOST_WITH_PORTS.replace("127.0.0.1", "127.0.0.2")
    full = nmap_xml(HOST_WITH_PORTS + "\n" + second, finished=False)
    cut = full[: full.index('<times srtt="84"', full.index("127.0.0.2"))]  # power cut inside host 2
    path = write_file(tmp_path / "scan.xml", cut)
    nmapscript.handle_xml(path, str(tmp_path / "out"))
    events = {event["network"]["destination_ip"]: event for event in events_in(tmp_path / "out")}
    assert events["127.0.0.1"]["error"]["has_error"] is False
    assert events["127.0.0.2"]["error"]["has_error"] is True
    assert "cut off" in events["127.0.0.2"]["error"]["message"]
    assert events["127.0.0.2"]["error"]["raw_log"].startswith("<host")


def test_unfinished_run_warns(tmp_path, caplog):
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_WITH_PORTS, finished=False))
    nmapscript.load_nmap_xml(path)
    assert "no end marker" in caplog.text


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "not found"),
        ("", "is empty"),
        ("   \n\t", "is empty"),
        ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><nmaprun>&a;</nmaprun>', "declares XML entities"),
        ("<other><host/></other>", "not an nmap XML file"),
        ("\x00\x01garbage", "corrupt beyond recovery"),
    ],
)
def test_bad_xml_files_are_rejected(tmp_path, content, message):
    path = tmp_path / "scan.xml"
    if content is not None:
        write_file(path, content)
    with pytest.raises(nmapscript.XMLHandlingError, match=message):
        nmapscript.load_nmap_xml(str(path))
    assert nmapscript.handle_xml(str(path), str(tmp_path / "out")) is False


def test_external_dtd_is_never_fetched(tmp_path):
    # parses (no_network=True, resolve_entities=False), but nothing from the DTD is loaded
    path = write_file(tmp_path / "scan.xml", '<!DOCTYPE nmaprun SYSTEM "http://127.0.0.1:9/x.dtd"><nmaprun/>')
    assert nmapscript.load_nmap_xml(path).tag == "nmaprun"


def test_handle_xml_default_output_directory_follows_setting(tmp_path, monkeypatch):
    # Regression: the default argument was bound at import time, ignoring later changes
    monkeypatch.setattr(nmapscript, "SCAN_OUTPUT_DIRECTORY", str(tmp_path / "late"))
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_WITH_PORTS))
    assert nmapscript.handle_xml(path) is True
    assert len(events_in(tmp_path / "late")) == 1


def test_no_hosts_writes_an_error_event(tmp_path):
    path = write_file(tmp_path / "scan.xml", nmap_xml(""))
    assert nmapscript.handle_xml(path, str(tmp_path / "out")) is True
    [event] = events_in(tmp_path / "out")
    assert event["error"]["has_error"] is True
    assert event["error"]["message"] == "Scan result contains no host entries"
    assert event["payload"] == {}
    assert event["network"]["destination_ip"] is None


def test_host_without_address_is_flagged(tmp_path):
    host = '<host><status state="up" reason="x"/><times srtt="1" rttvar="1" to="1"/></host>'
    path = write_file(tmp_path / "scan.xml", nmap_xml(host))
    nmapscript.handle_xml(path, str(tmp_path / "out"))
    [event] = events_in(tmp_path / "out")
    assert "no IP address" in event["error"]["message"]
    assert event["network"]["destination_ip"] is None


def test_malformed_port_is_flagged(tmp_path):
    host = HOST_WITH_PORTS.replace('portid="22"', 'portid="ssh"')
    path = write_file(tmp_path / "scan.xml", nmap_xml(host))
    nmapscript.handle_xml(path, str(tmp_path / "out"))
    [event] = events_in(tmp_path / "out")
    assert "malformed port entry" in event["error"]["message"]
    assert event["payload"]["open_ports"] == [80]


def test_hostile_hostname_is_data_not_log_lines(tmp_path, caplog):
    host = HOST_WITH_PORTS.replace('name="localhost"', 'name="evil&#10;CRITICAL fake"')
    path = write_file(tmp_path / "scan.xml", nmap_xml(host))
    nmapscript.handle_xml(path, str(tmp_path / "out"))
    [event] = events_in(tmp_path / "out")
    assert event["payload"]["hostnames"][0]["name"] == "evil\nCRITICAL fake"


def test_ipv6_and_mac_addresses(tmp_path):
    host = HOST_WITH_PORTS.replace(
        '<address addr="127.0.0.1" addrtype="ipv4"/>',
        '<address addr="::1" addrtype="ipv6"/><address addr="AA:BB:CC:DD:EE:FF" addrtype="mac" vendor="ACME"/>',
    )
    path = write_file(tmp_path / "scan.xml", nmap_xml(host))
    nmapscript.handle_xml(path, str(tmp_path / "out"))
    [event] = events_in(tmp_path / "out")
    assert event["network"]["destination_ip"] == "::1"
    assert event["payload"]["mac_vendor"] == "ACME"


def test_script_data_parsing():
    from lxml import etree

    script = etree.fromstring(
        '<script id="x" output="o"><elem key="a">1</elem><table key="t"><elem>u1</elem><elem>u2</elem></table>'
        "<elem>loose</elem></script>"
    )
    assert nmapscript.parse_script(script) == {
        "id": "x",
        "output": "o",
        "data": {"a": "1", "t": ["u1", "u2"], "_values": ["loose"]},
    }


@pytest.mark.parametrize("epoch", [None, 10**20, -(10**20)])
def test_epoch_to_iso_never_crashes(epoch):
    assert nmapscript.epoch_to_iso(epoch) is None


def test_bad_host_times_fall_back_to_run_start():
    from lxml import etree

    host = etree.fromstring('<host starttime="x" endtime="99999999999999999999"/>')
    assert nmapscript.get_host_timestamp(host, {"start": "2026-01-01T00:00:00Z"}) == "2026-01-01T00:00:00Z"


# ___ atomic writing ___
def test_atomic_write_leaves_no_temp_files(tmp_path):
    nmapscript.write_json_atomic(str(tmp_path / "a.json"), {"x": 1})
    assert os.listdir(tmp_path) == ["a.json"]


def test_failed_atomic_write_cleans_up(tmp_path):
    with pytest.raises(TypeError):
        nmapscript.write_json_atomic(str(tmp_path / "a.json"), {"x": object()})  # type: ignore[dict-item]
    assert os.listdir(tmp_path) == []


def test_stale_temp_files_are_removed(tmp_path):
    out = tmp_path / "out"
    write_file(out / ".event-abc.tmp", "half")
    write_file(out / "keep.json", "{}")
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_WITH_PORTS))
    nmapscript.handle_xml(path, str(out))
    names = os.listdir(out)
    assert ".event-abc.tmp" not in names
    assert "keep.json" in names


def test_unwritable_output_directory_fails(tmp_path):
    blocker = write_file(tmp_path / "out", "a file, not a directory")
    path = write_file(tmp_path / "scan.xml", nmap_xml(HOST_WITH_PORTS))
    assert nmapscript.handle_xml(path, blocker) is False
