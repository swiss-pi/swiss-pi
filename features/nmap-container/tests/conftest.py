import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import nmapscript  # noqa: E402

REAL_GET_LOCAL_NETWORKS = nmapscript.get_local_networks
# Fake local interfaces, so the tests don't depend on the network of the machine running them
LOCAL_NETWORKS = [
    nmapscript.ipaddress.ip_network("127.0.0.0/8"),
    nmapscript.ipaddress.ip_network("10.0.0.0/8"),
    nmapscript.ipaddress.ip_network("::1/128"),
]


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every test gets its own config / output / work directories and a cleared STOP flag."""
    monkeypatch.setattr(nmapscript, "NMAP_CONFIGURATION_FILE", str(tmp_path / "nmap.json"))
    monkeypatch.setattr(nmapscript, "NMAP_LASTKNOWNGOOD_FILE", str(tmp_path / "nmap.lastknowngood.json"))
    monkeypatch.setattr(nmapscript, "SCAN_OUTPUT_DIRECTORY", str(tmp_path / "output"))
    monkeypatch.setattr(nmapscript, "SCAN_WORK_DIRECTORY", str(tmp_path / "work"))
    monkeypatch.setattr(nmapscript, "KILL_GRACE_SECONDS", 1)
    monkeypatch.setattr(nmapscript, "get_local_networks", lambda: list(LOCAL_NETWORKS))
    nmapscript.STOP.clear()
    yield
    nmapscript.STOP.clear()


VALID_CONFIG = {
    "scan": True,
    "mode": "interval",
    "interval_seconds": 3600,
    "schedule": [],
    "target": ["127.0.0.1"],
    "flags": ["-T4", "-F"],
    "ping-scan-flags": [],
    "timeout": -1,
}


@pytest.fixture
def write_config(tmp_path: Path):
    def write(user: object = None, last_known_good: object = None, raw_user: str | bytes | None = None) -> None:
        if raw_user is not None:
            path = tmp_path / "nmap.json"
            if isinstance(raw_user, bytes):
                path.write_bytes(raw_user)
            else:
                path.write_text(raw_user, encoding="utf-8")
        elif user is not None:
            (tmp_path / "nmap.json").write_text(json.dumps(user), encoding="utf-8")
        if last_known_good is not None:
            (tmp_path / "nmap.lastknowngood.json").write_text(json.dumps(last_known_good), encoding="utf-8")

    return write


@pytest.fixture
def fake_nmap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Installs a fake nmap binary. `body` is Python code with `args` (argv[1:]) and
    `xml_path` (the -oX value or None) available."""

    def install(body: str) -> Path:
        script = tmp_path / "fake-nmap"
        script.write_text(
            f"#!{sys.executable}\n"
            "import sys, time\n"
            "args = sys.argv[1:]\n"
            "xml_path = args[args.index('-oX') + 1] if '-oX' in args else None\n"
            + textwrap.dedent(body)
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(nmapscript, "NMAP_BINARY", str(script))
        return script

    return install


def nmap_xml(hosts: str, finished: bool = True, args: str = "nmap -oX x 127.0.0.1") -> str:
    runstats = (
        '<runstats><finished time="1796942211" elapsed="0.01" exit="success"/>'
        '<hosts up="1" down="0" total="1"/></runstats>'
        if finished
        else ""
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<nmaprun scanner="nmap" args="{args}" start="1796942211" version="7.98" xmloutputversion="1.05">\n'
        '<scaninfo type="syn" protocol="tcp" numservices="100" services="1-100"/>\n'
        f"{hosts}\n{runstats}\n</nmaprun>\n"
    )


HOST_WITH_PORTS = """<host starttime="1796942211" endtime="1796942212">
<status state="up" reason="localhost-response" reason_ttl="0"/>
<address addr="127.0.0.1" addrtype="ipv4"/>
<hostnames><hostname name="localhost" type="PTR"/></hostnames>
<ports>
<extraports state="closed" count="98"><extrareasons reason="reset" count="98" proto="tcp" ports="1-21"/></extraports>
<port protocol="tcp" portid="80"><state state="open" reason="syn-ack" reason_ttl="64"/>
<service name="http" product="nginx" method="probed" conf="10"><cpe>cpe:/a:igor_sysoev:nginx</cpe></service></port>
<port protocol="tcp" portid="22"><state state="open" reason="syn-ack" reason_ttl="64"/><service name="ssh" method="table" conf="3"/></port>
</ports>
<times srtt="84" rttvar="5000" to="100000"/>
</host>"""

# What nmap writes as root for `nmap -sn 127.0.0.1`: no RTT measurement -> no <times>
HOST_LOCALHOST_PING = """<host><status state="up" reason="localhost-response" reason_ttl="0"/>
<address addr="127.0.0.1" addrtype="ipv4"/>
<hostnames><hostname name="localhost" type="PTR"/></hostnames>
</host>"""


def write_file(path: Path, content: str | bytes) -> str:
    os.makedirs(path.parent, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return str(path)
