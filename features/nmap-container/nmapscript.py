import contextlib
import ipaddress
import json
import logging
import logging.handlers
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import IO, Callable, TypedDict, cast
from xml.etree.ElementTree import ParseError

import defusedxml.ElementTree as DefusedElementTree
from defusedxml import DefusedXmlException
from lxml import etree
from rich.logging import RichHandler

type JSON = dict[str, JSON] | list[JSON] | str | int | float | bool | None


#* __________ Settings __________
# Paths can be overridden with environment variables so the backend can mount them anywhere
NMAP_CONFIGURATION_FILE = os.environ.get("NMAP_CONFIG_FILE", "./nmap.json")
NMAP_LASTKNOWNGOOD_FILE = os.environ.get("NMAP_LASTKNOWNGOOD_FILE", "./nmap.lastknowngood.json")
SCAN_OUTPUT_DIRECTORY = os.environ.get("NMAP_OUTPUT_DIR", "./output")
SCAN_WORK_DIRECTORY = os.environ.get("NMAP_WORK_DIR", "./work")
LOG_FILE = os.environ.get("NMAP_LOG_FILE", "./logs/nmap.log")
LOG_LEVEL = os.environ.get("NMAP_LOG_LEVEL", "INFO").upper()
# NMAP_RUN_ONCE=1: load the config, scan once (if enabled) and exit. Useful for testing
RUN_ONCE = os.environ.get("NMAP_RUN_ONCE") == "1"
NMAP_BINARY = "nmap"
IP_BINARY = "ip"

LOG_MAX_BYTES = 5 * 1024 * 1024  # FIFO: when the file is full the oldest entries are dropped
LOG_BACKUP_COUNT = 2
NMAP_OUTPUT_LOG_LIMIT = 64 * 1024  # only the last 64 KiB of nmap stdout/stderr are logged

CONFIG_POLL_SECONDS = 5
NMAP_POLL_SECONDS = 1
KILL_GRACE_SECONDS = 5

MIN_INTERVAL_SECONDS = 60
MAX_INTERVAL_SECONDS = 30 * 24 * 3600
MIN_TIMEOUT = 1
MAX_TIMEOUT = 24 * 3600
MIN_PING_TIMEOUT = 30
MAX_HOSTS_PER_TARGET = 65536  # bigger networks (e.g. a /8 or an IPv6 /64) can't be ping-scanned in reasonable time

SCAN_MODES = ("interval", "scheduled")
SCHEDULE_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

APPROVED_FLAGS = [
    "-T0",
    "-T1",
    "-T2",
    "-T3",
    "-T4",
    "-T5",
    "-A",
    "-v",
    "-vv",
    "-vvv",
    "-sS",
    "-sU",
    "-p-",
    "-Pn",
    "-sn",
    "-F",
    "-sV",
    "-O",
    "--version-light",
    "--traceroute",
]
PORT_RANGE = r"(?:[TUS]:)?\d{1,5}(?:-\d{1,5})?"
PORT_LIST = re.compile(rf"{PORT_RANGE}(?:,{PORT_RANGE}){{0,99}}")
MAX_RATE = re.compile(r"\d{1,7}(?:\.\d{1,3})?")
MAX_PORT = 65535


def valid_port_list(argument: str) -> bool:
    # the regex only checks the shape; nmap aborts on ports > 65535 or reversed ranges like 90-80
    if not PORT_LIST.fullmatch(argument):
        return False
    for part in argument.split(","):
        start, _, end = part.rpartition(":")[2].partition("-")
        if int(start) > MAX_PORT or (end and (int(end) > MAX_PORT or int(start) > int(end))):
            return False
    return True


def valid_max_rate(argument: str) -> bool:
    # nmap rejects a rate of 0
    return MAX_RATE.fullmatch(argument) is not None and float(argument) > 0


# Flags that take an argument, written as "flag=value" in the config. The value has to pass the check
APPROVED_FLAGS_WITH_ARGUMENTS: dict[str, Callable[[str], bool]] = {
    "--max-rate": valid_max_rate,
    "-p": valid_port_list,
}
# The ping scan always runs with -sn, so only timing / verbosity / rate flags make sense there
APPROVED_PING_SCAN_FLAGS = ["-T0", "-T1", "-T2", "-T3", "-T4", "-T5", "-v", "-vv", "-vvv"]
APPROVED_PING_SCAN_FLAGS_WITH_ARGUMENTS = {"--max-rate": APPROVED_FLAGS_WITH_ARGUMENTS["--max-rate"]}


class DEFAULT_SCANS(Enum):
    NO_DEFAULT = 0
    INTENSE = 1
    INTENSE_AND_UDP = 2
    INTENSE_ALL_TCP = 3
    PING_SCAN = 4
    QUICK = 5
    QUICK_PLUS = 6
    QUICK_TRACEROUTE = 7
    REGULAR = 8


# Seconds per device
DEFAULT_TIMEOUT: dict[DEFAULT_SCANS, int] = {
    DEFAULT_SCANS.INTENSE: 300,
    DEFAULT_SCANS.INTENSE_AND_UDP: 2700,
    DEFAULT_SCANS.INTENSE_ALL_TCP: 1200,
    DEFAULT_SCANS.PING_SCAN: 5,
    DEFAULT_SCANS.QUICK: 20,
    DEFAULT_SCANS.QUICK_PLUS: 90,
    DEFAULT_SCANS.QUICK_TRACEROUTE: 5,
    DEFAULT_SCANS.REGULAR: 120,
}

STOP = threading.Event()  # set by SIGTERM / SIGINT (docker stop)


#* __________ Logging __________
log = logging.getLogger("nmap")

LOG_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def neutralize(text: str) -> str:
    """Escapes control characters, so a value (e.g. a hostname from the scan or a
    config entry) can never start a fake log line or inject terminal escape sequences."""
    return CONTROL_CHARACTERS.sub(lambda match: LOG_ESCAPES.get(match.group(), f"\\u{ord(match.group()):04x}"), text)


class SanitizingFormatter(logging.Formatter):
    """Every record (including stack traces) ends up as exactly one clean line."""

    def format(self, record: logging.LogRecord) -> str:
        return neutralize(super().format(record))


def setup_logging() -> None:
    log.setLevel(LOG_LEVEL if LOG_LEVEL in logging.getLevelNamesMapping() else logging.INFO)
    log.propagate = False

    # markup=False: log messages are never interpreted as rich markup
    console_handler = RichHandler(markup=False, rich_tracebacks=False, show_path=False)
    console_handler.setFormatter(SanitizingFormatter("%(message)s"))
    log.addHandler(console_handler)

    try:
        os.makedirs(os.path.dirname(os.path.abspath(LOG_FILE)), exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
        )
    except OSError as e:
        log.error("Log file '%s' is not usable (%s). Logging to the console only", LOG_FILE, e.strerror)
        return
    file_formatter = SanitizingFormatter("%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%SZ")
    file_formatter.converter = time.gmtime
    file_handler.setFormatter(file_formatter)
    log.addHandler(file_handler)


#* __________ Accessing Configurationfiles __________
class SanitizedConfig(TypedDict):
    scan: bool
    mode: str
    interval_seconds: int
    schedule: list[str]
    target: list[str]
    flags: list[str]
    ping_scan_flags: list[str]
    timeout: int


def read_config_file(path: str, name: str) -> dict[str, JSON] | None:
    try:
        # utf-8-sig: Windows editors (e.g. Notepad) like to prepend a BOM, which json rejects
        with open(path, encoding="utf-8-sig") as file:
            data = cast(JSON, json.load(file))
    except FileNotFoundError:
        log.error("%s '%s' not found", name, path)
        return None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        log.error("%s '%s' is in the wrong format: %s", name, path, e)
        return None
    except OSError as e:
        log.error("%s '%s' could not be read: %s", name, path, e.strerror)
        return None

    if not isinstance(data, dict):
        log.error("%s '%s' is in the wrong format: the top level has to be a JSON object", name, path)
        return None

    log.info("%s loaded", name)
    return data


#* ___ Validators: return the cleaned value, or None if the entry has the wrong format ___
def validate_bool(value: JSON) -> bool | None:
    return value if type(value) is bool else None


def validate_mode(value: JSON) -> str | None:
    return value if isinstance(value, str) and value in SCAN_MODES else None


def validate_interval(value: JSON) -> int | None:
    if type(value) is not int:
        return None
    # An out-of-range number is a clear intent ("as often as possible" / "very rarely"), so it is
    # clamped instead of silently replaced with the last known good value (which may be hours)
    clamped = max(MIN_INTERVAL_SECONDS, min(value, MAX_INTERVAL_SECONDS))
    if clamped != value:
        log.warning(
            "interval_seconds %d is out of range (%d-%ds). Using %ds",
            value, MIN_INTERVAL_SECONDS, MAX_INTERVAL_SECONDS, clamped,
        )
    return clamped


def validate_schedule(value: JSON) -> list[str] | None:
    if not isinstance(value, list):
        return None
    times: list[str] = []
    for entry in value:
        if isinstance(entry, str) and SCHEDULE_TIME.fullmatch(entry):
            times.append(entry)
        else:
            log.warning("Schedule entry %r skipped: expected 'HH:MM' (UTC)", entry)
    if len(value) > 0 and len(times) == 0:
        return None
    return sorted(set(times))


def validate_targets(value: JSON) -> list[str] | None:
    if not isinstance(value, list):
        return None
    targets = approve_targets(value)
    return targets if len(targets) > 0 else None


def validate_flags(value: JSON) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return approve_flags(value, APPROVED_FLAGS, APPROVED_FLAGS_WITH_ARGUMENTS)


def validate_ping_scan_flags(value: JSON) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return approve_flags(value, APPROVED_PING_SCAN_FLAGS, APPROVED_PING_SCAN_FLAGS_WITH_ARGUMENTS)


def validate_timeout(value: JSON) -> int | None:
    # -1 (or any value <= 0) means "calculate the timeout"; the range check happens in adjust_timeout
    return value if type(value) is int else None


@dataclass(frozen=True)
class ConfigEntry:
    key: str  # key in the JSON file
    field: str  # key in SanitizedConfig
    validate: Callable[[JSON], object | None]
    default: Callable[[], object]


CONFIG_ENTRIES = [
    ConfigEntry("scan", "scan", validate_bool, lambda: False),
    ConfigEntry("mode", "mode", validate_mode, lambda: "interval"),
    ConfigEntry("interval_seconds", "interval_seconds", validate_interval, lambda: 3600),
    ConfigEntry("schedule", "schedule", validate_schedule, lambda: []),
    ConfigEntry("target", "target", validate_targets, lambda: []),
    ConfigEntry("flags", "flags", validate_flags, lambda: []),
    ConfigEntry("ping-scan-flags", "ping_scan_flags", validate_ping_scan_flags, lambda: []),
    ConfigEntry("timeout", "timeout", validate_timeout, lambda: -1),
]


def load_config() -> SanitizedConfig:
    """Datenzugriff -> Datei gefunden? -> richtiger Format? -> für jeden Eintrag: richtiger Format?
    If the user file is missing or broken the whole last known good file is used.
    If a single entry is broken only that entry is taken from the last known good file."""
    last_known_good: list[dict[str, JSON] | None] = []

    def get_last_known_good() -> dict[str, JSON] | None:
        if len(last_known_good) == 0:  # only read when it is actually needed
            last_known_good.append(read_config_file(NMAP_LASTKNOWNGOOD_FILE, "Last known good configuration"))
        return last_known_good[0]

    config = read_config_file(NMAP_CONFIGURATION_FILE, "User configuration")
    using_last_known_good = config is None
    if config is None:
        log.info("Proceeding with the last known good configuration")
        config = get_last_known_good()
    # Neither file is usable: every entry falls back to its default, so a warning per entry would only be noise
    no_config_file = config is None
    if no_config_file:
        log.warning("No usable configuration file. Using the defaults (scanning is disabled)")

    known_keys = {entry.key for entry in CONFIG_ENTRIES}
    for key in config or {}:
        if key not in known_keys:
            log.warning("Unknown configuration entry %r ignored", key)

    def lookup(source: dict[str, JSON] | None, name: str, entry: ConfigEntry) -> object | None:
        """Validated value of `entry` in `source`. Warns if the entry is missing or has the wrong format."""
        if source is None:
            return None  # the file itself is missing / broken, that was already logged
        if entry.key not in source:
            log.warning("Configuration entry '%s' is missing in the %s", entry.key, name)
            return None
        value = entry.validate(source[entry.key])
        if value is None:
            log.warning("Configuration entry '%s' has the wrong format in the %s", entry.key, name)
        return value

    resolved: dict[str, object] = {}
    for entry in CONFIG_ENTRIES:
        if using_last_known_good:
            value = lookup(config, "last known good configuration", entry)
        else:
            value = lookup(config, "user configuration", entry)
            if value is None:
                value = lookup(get_last_known_good(), "last known good configuration", entry)
                if value is not None:
                    log.warning("Using the last known good value for '%s': %s", entry.key, json.dumps(value))

        if value is None:
            value = entry.default()
            if not no_config_file:
                log.warning("No valid value for '%s'. Using the default %s", entry.key, json.dumps(value))

        resolved[entry.field] = value

    sanitized = cast(SanitizedConfig, resolved)

    if sanitized["mode"] == "scheduled" and len(sanitized["schedule"]) == 0:
        log.warning("Mode is 'scheduled' but the schedule is empty. Falling back to mode 'interval'")
        sanitized["mode"] = "interval"

    if sanitized["scan"] and len(sanitized["target"]) == 0:
        log.error("Scanning is enabled but no valid target is configured. Scanning is disabled until the configuration changes")
        sanitized["scan"] = False

    log.info("Effective configuration: %s", json.dumps(sanitized))
    return sanitized


#* ___ User input cleaning (command injection) ___
def clean_target(target: str) -> str | None:
    target = target.strip()
    # if starting with a dash: reject immediately (would be read as an nmap option)
    if len(target) == 0 or target.startswith("-"):
        log.warning("Target %r skipped: not a valid IP address or subnet", target)
        return None

    with contextlib.suppress(ValueError):
        return str(ipaddress.ip_address(target))

    try:
        network = ipaddress.ip_network(target, strict=False)
    except ValueError:
        log.warning("Target %r skipped: not a valid IP address or subnet", target)
        return None

    if network.num_addresses > MAX_HOSTS_PER_TARGET:
        log.warning("Target %r skipped: %d addresses, at most %d per target are allowed", target, network.num_addresses, MAX_HOSTS_PER_TARGET)
        return None
    return str(network)


def approve_targets(target_list: list[JSON]) -> list[str]:
    approved_target_list: list[str] = []
    for target in target_list:
        if not isinstance(target, str):
            log.warning("Target %r skipped: not a string", target)
            continue
        cleaned = clean_target(target)
        if cleaned is not None and cleaned not in approved_target_list:
            approved_target_list.append(cleaned)
    return approved_target_list


def approve_flags(flag_list: list[JSON], allowed: list[str], allowed_with_arguments: dict[str, Callable[[str], bool]]) -> list[str]:
    approved_flag_list: list[str] = []
    for flag in flag_list:
        if not isinstance(flag, str):
            log.warning("Flag %r skipped: not a string", flag)
            continue

        approved: list[str]
        if flag in allowed:
            approved = [flag]
        else:
            name, separator, argument = flag.partition("=")
            check = allowed_with_arguments.get(name)
            if check is None or separator == "" or not check(argument):
                log.warning("Flag %r skipped: not approved", flag)
                continue
            # "-p=22,80" -> ["-p", "22,80"] (nmap does not understand "-p=...")
            approved = [name, argument]

        if approved[0] in approved_flag_list:
            log.warning("Flag %r skipped: duplicate", flag)
            continue
        approved_flag_list.extend(approved)
    return approved_flag_list


#*__________ Preparing for Scan (Timeout am Input anpassen) __________
def check_if_default_scan(flags: list[str]) -> DEFAULT_SCANS:
    match flags:
        case ["-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE
        case ["-sS", "-sU", "-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE_AND_UDP
        case ["-p-", "-T4", "-A", "-v"]:
            return DEFAULT_SCANS.INTENSE_ALL_TCP
        case ["-sn"]:
            return DEFAULT_SCANS.PING_SCAN
        case ["-T4", "-F"]:
            return DEFAULT_SCANS.QUICK
        case ["-sV", "-T4", "-O", "-F", "--version-light"]:
            return DEFAULT_SCANS.QUICK_PLUS
        case ["-sn", "--traceroute"]:
            return DEFAULT_SCANS.QUICK_TRACEROUTE
        case []:
            return DEFAULT_SCANS.REGULAR
        case _:
            return DEFAULT_SCANS.NO_DEFAULT


def estimate_timeout(flags: list[str]) -> int:
    """Rough upper bound (seconds per device) for flag combinations that are not a default scan."""
    if "-sn" in flags:
        timeout = DEFAULT_TIMEOUT[DEFAULT_SCANS.PING_SCAN]
    elif "-p-" in flags:
        timeout = DEFAULT_TIMEOUT[DEFAULT_SCANS.INTENSE_ALL_TCP]
    elif "-F" in flags:
        timeout = DEFAULT_TIMEOUT[DEFAULT_SCANS.QUICK]
    else:
        timeout = DEFAULT_TIMEOUT[DEFAULT_SCANS.REGULAR]

    if "-sU" in flags:
        timeout += DEFAULT_TIMEOUT[DEFAULT_SCANS.INTENSE_AND_UDP]
    if any(flag in flags for flag in ("-A", "-sV", "-O")):
        timeout += 180
    if "-A" in flags or "--traceroute" in flags:
        timeout += 10

    # slower timing templates wait (much) longer between probes
    timing_multiplier = {"-T0": 20, "-T1": 5, "-T2": 2}
    for flag, multiplier in timing_multiplier.items():
        if flag in flags:
            timeout *= multiplier

    return min(timeout, MAX_TIMEOUT)


def recommended_timeout(flags: list[str]) -> int:
    default_scan = check_if_default_scan(flags)
    if default_scan != DEFAULT_SCANS.NO_DEFAULT:
        return DEFAULT_TIMEOUT[default_scan]
    return estimate_timeout(flags)


def adjust_timeout(user_timeout: int, flags: list[str]) -> int:
    recommended = recommended_timeout(flags)

    # Timeout vom User vorgegeben?
    if user_timeout <= 0:
        log.info("No timeout set. Using the calculated timeout of %ds per device", recommended)
        return recommended

    # Timeout in range?
    if not MIN_TIMEOUT <= user_timeout <= MAX_TIMEOUT:
        log.warning(
            "Timeout %ds is out of range (%d-%ds). Using the calculated timeout of %ds per device",
            user_timeout, MIN_TIMEOUT, MAX_TIMEOUT, recommended,
        )
        return recommended

    # Timeout passend?
    if user_timeout < recommended:
        log.warning("Timeout may be too short. Recommended timeout: %ds per device", recommended)

    log.info("Using the user timeout of %ds per device", user_timeout)
    return user_timeout


def calculate_ping_timeout(targets: list[str]) -> int:
    number_of_ips = sum(ipaddress.ip_network(target, strict=False).num_addresses for target in targets)
    timeout = number_of_ips * DEFAULT_TIMEOUT[DEFAULT_SCANS.PING_SCAN]
    return max(MIN_PING_TIMEOUT, min(timeout, MAX_TIMEOUT))


#* __________ Scanning __________
class NmapResult(Enum):
    SUCCESS = 0
    NOT_STARTED = 1
    FAILED = 2
    TIMEOUT = 3
    STOPPED = 4


def nmap_environment() -> dict[str, str]:
    # UTC + 0 for every timestamp nmap writes
    return dict(os.environ, TZ="UTC")


def kill_process(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        _ = process.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        _ = process.wait()


def read_tail(file: IO[bytes]) -> str:
    _ = file.seek(0, os.SEEK_END)
    size = file.tell()
    _ = file.seek(max(0, size - NMAP_OUTPUT_LOG_LIMIT))
    return file.read().decode("utf-8", errors="replace")


def run_nmap(arguments: list[str], timeout: int, description: str) -> NmapResult:
    """Runs nmap without a shell. Kills it when the timeout is reached or the container is stopped."""
    command = [NMAP_BINARY, *arguments]
    log.info("Starting %s: %s (timeout %ds)", description, shlex.join(command), timeout)

    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, env=nmap_environment()
            )
        except (OSError, ValueError):
            log.exception("%s could not be started", description)
            return NmapResult.NOT_STARTED

        deadline = time.monotonic() + timeout
        result: NmapResult | None = None
        while result is None:
            try:
                return_code = process.wait(timeout=NMAP_POLL_SECONDS)
                result = NmapResult.SUCCESS if return_code == 0 else NmapResult.FAILED
            except subprocess.TimeoutExpired:
                if STOP.is_set():
                    log.warning("Stop requested. Killing %s", description)
                    kill_process(process)
                    result = NmapResult.STOPPED
                elif time.monotonic() >= deadline:
                    log.error("%s timed out after %ds. Killing nmap", description, timeout)
                    kill_process(process)
                    result = NmapResult.TIMEOUT

        for line in read_tail(stdout).splitlines():
            log.debug("nmap: %s", line)
        for line in read_tail(stderr).splitlines():
            log.warning("nmap: %s", line)

    if result == NmapResult.FAILED:
        log.error("%s failed with exit code %d", description, process.returncode)
    elif result == NmapResult.SUCCESS:
        log.info("%s finished", description)
    return result


def split_by_ip_version(targets: list[str]) -> dict[int, list[str]]:
    # nmap needs -6 for IPv6 targets, so IPv4 and IPv6 can't be scanned in the same run
    families: dict[int, list[str]] = {4: [], 6: []}
    for target in targets:
        families[ipaddress.ip_network(target, strict=False).version].append(target)
    return {version: family for version, family in families.items() if len(family) > 0}


def get_active_hosts(root: etree._Element) -> list[str]:
    active: list[str] = []
    for host in root.findall("host"):
        status = host.find("status")
        if status is None or status.get("state") != "up":
            continue
        ip = get_host_ip(host)
        if ip is None:
            continue
        # never pass data from the XML to nmap without validating it again
        try:
            active.append(str(ipaddress.ip_address(ip)))
        except ValueError:
            log.warning("Ping scan returned an invalid address %r. Skipped", ip)
    return active


def scan_for_active_devices(targets: list[str], ping_scan_flags: list[str]) -> list[str] | None:
    """Nmap -sn scan -> Geräte im Netz. Returns None if no ping scan worked at all."""
    devices: list[str] = []
    any_succeeded = False

    for version, family_targets in split_by_ip_version(targets).items():
        xml_path = os.path.join(SCAN_WORK_DIRECTORY, f"ping_scan_ipv{version}.xml")
        arguments = ["-sn", "-oX", xml_path, *(["-6"] if version == 6 else []), *ping_scan_flags, *family_targets]
        result = run_nmap(arguments, calculate_ping_timeout(family_targets), f"IPv{version} ping scan")
        if result == NmapResult.STOPPED:
            return None
        if result != NmapResult.SUCCESS:
            continue

        try:
            root = load_nmap_xml(xml_path)
        except XMLHandlingError as e:
            log.error("%s", e)
            continue

        any_succeeded = True
        for device in get_active_hosts(root):
            if device not in devices:
                devices.append(device)

    if not any_succeeded:
        log.error("No ping scan succeeded. Scan aborted")
        return None

    log.info("Ping scan found %d active device(s)", len(devices))
    return devices


def scan_devices(devices: list[str], flags: list[str], timeout: int) -> list[str]:
    """Gerät mit Scantype scannen -> XML abspeichern, one device at the time. Returns the written XML files."""
    xml_paths: list[str] = []
    for index, device in enumerate(devices, start=1):
        if STOP.is_set():
            break
        xml_path = os.path.join(SCAN_WORK_DIRECTORY, f"scan_{index:05d}.xml")
        ipv6 = ipaddress.ip_address(device).version == 6
        arguments = ["-oX", xml_path, *(["-6"] if ipv6 else []), *flags, device]

        result = run_nmap(arguments, timeout, f"scan of {device} ({index}/{len(devices)})")
        if result == NmapResult.SUCCESS:
            xml_paths.append(xml_path)
        elif result == NmapResult.STOPPED:
            break
    return xml_paths


def prepare_work_directory() -> None:
    os.makedirs(SCAN_WORK_DIRECTORY, exist_ok=True)
    # results of an older run must never be parsed again
    with os.scandir(SCAN_WORK_DIRECTORY) as entries:
        for entry in entries:
            if entry.is_file() and entry.name.endswith(".xml"):
                os.unlink(entry.path)


type Network = ipaddress.IPv4Network | ipaddress.IPv6Network
INTERFACE_ADDRESS = re.compile(r"\binet6?\s+(\S+)")


def get_local_networks() -> list[Network] | None:
    """Networks of the local interfaces (from `ip -o addr show`). None if they can't be determined."""
    try:
        result = subprocess.run(
            [IP_BINARY, "-o", "addr", "show"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Local networks could not be determined (%s). Targets are not checked", e)
        return None

    networks: list[Network] = []
    for address in INTERFACE_ADDRESS.findall(result.stdout.decode("utf-8", errors="replace")):
        with contextlib.suppress(ValueError):
            network = ipaddress.ip_network(address, strict=False)
            if network not in networks:
                networks.append(network)
    if len(networks) == 0:
        log.warning("No local networks found. Targets are not checked")
        return None
    return networks


def filter_existing_targets(targets: list[str]) -> list[str]:
    """Drops targets that are not part of a network of a local interface: nmap would only
    waste time on them and end with inconclusive errors."""
    local_networks = get_local_networks()
    if local_networks is None:
        return targets

    existing: list[str] = []
    for target in targets:
        network = ipaddress.ip_network(target, strict=False)
        if any(network.version == local.version and network.overlaps(local) for local in local_networks):
            existing.append(target)
        else:
            log.warning("Target %r skipped: the subnet does not exist on any local interface", target)
    return existing


def write_error_event(message: str, raw_log: str | None = None, output_directory: str | None = None) -> bool:
    """Writes an event without scan data, so the backend sees that a scan cycle produced no results."""
    if output_directory is None:
        output_directory = SCAN_OUTPUT_DIRECTORY
    event_id = str(uuid.uuid4())
    event: dict[str, JSON] = {
        "metadata": {
            "event_id": event_id,
            "timestamp": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": "nmap",
            "event_type": "scan",
            "severity": "info",
        },
        "network": {"source_ip": None, "source_port": None, "destination_ip": None, "destination_port": None},
        "payload": {},
        "error": {"has_error": True, "message": message, "raw_log": raw_log},
    }
    try:
        os.makedirs(output_directory, exist_ok=True)
        write_json_atomic(os.path.join(output_directory, event_id + ".json"), event)
    except OSError as e:
        log.error("Error event %s could not be written: %s", event_id, e.strerror)
        return False
    log.info("Error event %s written: %s", event_id, message)
    return True


def run_scan_cycle(config: SanitizedConfig) -> bool:
    try:
        prepare_work_directory()
    except OSError as e:
        log.error("Work directory '%s' is not usable: %s", SCAN_WORK_DIRECTORY, e.strerror)
        return False

    timeout = adjust_timeout(config["timeout"], config["flags"])

    targets = filter_existing_targets(config["target"])
    if len(targets) == 0:
        log.error("None of the targets exists on a local interface. Scan aborted")
        write_error_event("No scan: none of the targets exists on a local interface", ", ".join(config["target"]))
        return False

    devices = scan_for_active_devices(targets, config["ping_scan_flags"])
    if devices is None:
        return False
    if len(devices) == 0:
        log.warning("No active devices found. Nothing to scan")
        return write_error_event("No active hosts found", ", ".join(targets))

    xml_paths = scan_devices(devices, config["flags"], timeout)
    log.info("Scan finished: %d of %d device(s) scanned successfully", len(xml_paths), len(devices))

    results = [handle_xml(path) for path in xml_paths]
    return all(results) and len(xml_paths) == len(devices)


#* __________ Scheduling __________
def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


def next_scheduled_time(schedule: list[str], after: datetime) -> datetime:
    candidates: list[datetime] = []
    for day_offset in (0, 1):
        day = (after + timedelta(days=day_offset)).date()
        for entry in schedule:
            hour, minute = (int(part) for part in entry.split(":"))
            candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
            if candidate > after:
                candidates.append(candidate)
    return min(candidates)


def next_run_time(config: SanitizedConfig, last_run: datetime | None, now: datetime) -> datetime:
    if last_run is not None and last_run > now:
        # The clock went backwards (e.g. NTP correcting a Raspberry Pi without RTC).
        # Without this the next scan could be delayed by the size of the jump
        log.warning("System clock went backwards. Rescheduling from the current time")
        last_run = now
    if config["mode"] == "scheduled":
        return next_scheduled_time(config["schedule"], last_run or now)
    if last_run is None:
        return now
    return last_run + timedelta(seconds=config["interval_seconds"])


def file_fingerprint(path: str) -> tuple[int, int, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def config_fingerprint() -> tuple[tuple[int, int, int] | None, ...]:
    return (file_fingerprint(NMAP_CONFIGURATION_FILE), file_fingerprint(NMAP_LASTKNOWNGOOD_FILE))


def wait_until(due: datetime | None, fingerprint: tuple[tuple[int, int, int] | None, ...]) -> bool:
    """Sleeps until `due` (or forever if None) while watching the config files.
    Returns True if a config file changed, False if the time is up or a stop was requested."""
    while not STOP.is_set():
        wait_seconds: float = CONFIG_POLL_SECONDS
        if due is not None:
            remaining = (due - utc_now()).total_seconds()
            if remaining <= 0:
                return False
            wait_seconds = min(remaining, CONFIG_POLL_SECONDS)

        if STOP.wait(wait_seconds):
            return False
        if config_fingerprint() != fingerprint:
            log.info("Configuration file changed. Reloading")
            return True
    return False


#* __________ XML_HANDLING __________
TEMP_FILE_PREFIX = ".event-"
TEMP_FILE_SUFFIX = ".tmp"
IP_ADDRESS_TYPES = ("ipv4", "ipv6")


class XMLHandlingError(Exception):
    pass


def handle_xml(path: str, output_directory: str | None = None) -> bool:
    """Converts every <host> of the nmap XML output into one Unified-Schema JSON file.

    Every JSON file is written atomically, so a power cut leaves either the
    complete file or no file at all. Returns False if nothing could be processed
    or if writing at least one event failed.
    """
    # resolved at call time: a default argument would freeze the value from import time
    if output_directory is None:
        output_directory = SCAN_OUTPUT_DIRECTORY
    try:
        root = load_nmap_xml(path)
    except XMLHandlingError as e:
        log.error("%s", e)
        return False

    try:
        os.makedirs(output_directory, exist_ok=True)
        remove_stale_temp_files(output_directory)
    except OSError as e:
        log.error("Output directory '%s' is not usable: %s", output_directory, e.strerror)
        return False

    run_info = get_run_info(root)
    hosts = root.findall("host")
    if len(hosts) == 0:
        log.warning("Scan result '%s' contains no host entries", path)
        arguments = run_info["arguments"] if isinstance(run_info["arguments"], str) else None
        return write_error_event("Scan result contains no host entries", arguments, output_directory)

    written = 0
    invalid = 0
    failed = 0
    for host in hosts:
        event = build_event(host, run_info)
        event_error = cast(dict[str, JSON], event["error"])
        event_id = cast(str, cast(dict[str, JSON], event["metadata"])["event_id"])

        if event_error["has_error"]:
            invalid += 1
            log.warning("Host entry at line %s: %s", host.sourceline, event_error["message"])

        try:
            write_json_atomic(os.path.join(output_directory, event_id + ".json"), event)
            written += 1
        except OSError as e:
            failed += 1
            log.error("Event %s could not be written: %s", event_id, e.strerror)

    log.info(
        "XML handling of '%s' finished: %d event(s) written to '%s', %d invalid host entr(y/ies), %d write failure(s)",
        path, written, output_directory, invalid, failed,
    )
    return failed == 0


#* ___ Reading the XML ___
def create_xml_parser(recover: bool) -> etree.XMLParser:
    # no entity resolution and no network access: the XML is only data
    return etree.XMLParser(recover=recover, resolve_entities=False, no_network=True)


def load_nmap_xml(path: str) -> etree._Element:
    if not os.path.isfile(path):
        raise XMLHandlingError(f"Scan result '{path}' not found. Nmap did not write an XML output (did the scan run?)")

    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError as e:
        raise XMLHandlingError(f"Scan result '{path}' could not be read: {e.strerror}")

    if len(data.strip()) == 0:
        raise XMLHandlingError(f"Scan result '{path}' is empty. Nmap was probably interrupted before writing any results")

    # nmap never declares entities; such a file was tampered with
    if b"<!ENTITY" in data:
        raise XMLHandlingError(f"Scan result '{path}' declares XML entities. Refusing to parse it")

    # defusedxml guard: rejects entity expansion / external references
    corrupt = False
    try:
        _ = DefusedElementTree.fromstring(data)
    except DefusedXmlException as e:
        raise XMLHandlingError(f"Scan result '{path}' was rejected by defusedxml ({type(e).__name__})")
    except ParseError as e:
        corrupt = True
        log.error("Scan result '%s' is corrupt (%s). Trying to recover the valid host entries", path, e)

    root: etree._Element | None
    try:
        root = etree.fromstring(data, parser=create_xml_parser(recover=corrupt))
    except etree.XMLSyntaxError:
        root = None
    if root is None:
        raise XMLHandlingError(f"Scan result '{path}' is corrupt beyond recovery. No host entries could be read")

    if root.tag != "nmaprun":
        raise XMLHandlingError(f"Scan result '{path}' is not an nmap XML file (root element is <{root.tag}>)")

    finished = root.find("runstats/finished")
    if finished is None:
        log.warning("Scan result '%s' has no end marker. The scan did not finish, results may be incomplete", path)
    elif finished.get("exit") == "error":
        log.warning("Nmap reported an error: %s", finished.get("errormsg"))

    return root


#* ___ Building the events ___
def to_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def to_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def epoch_to_iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return None


def get_run_info(root: etree._Element) -> dict[str, JSON]:
    finished = root.find("runstats/finished")
    hosts = root.find("runstats/hosts")
    scan_info: list[JSON] = [
        {
            "type": info.get("type"),
            "protocol": info.get("protocol"),
            "number_of_services": to_int(info.get("numservices")),
        }
        for info in root.findall("scaninfo")
    ]
    return {
        "nmap_version": root.get("version"),
        "arguments": root.get("args"),
        "start": epoch_to_iso(to_int(root.get("start"))),
        "end": epoch_to_iso(to_int(finished.get("time"))) if finished is not None else None,
        "finished": finished is not None,
        "exit_status": finished.get("exit") if finished is not None else None,
        "elapsed_seconds": to_float(finished.get("elapsed")) if finished is not None else None,
        "hosts_up": to_int(hosts.get("up")) if hosts is not None else None,
        "hosts_down": to_int(hosts.get("down")) if hosts is not None else None,
        "hosts_total": to_int(hosts.get("total")) if hosts is not None else None,
        "scan_info": scan_info,
    }


def validate_host(host: etree._Element, run_finished: bool = False) -> list[str]:
    problems: list[str] = []

    if not any(address.get("addrtype") in IP_ADDRESS_TYPES and address.get("addr") for address in host.findall("address")):
        problems.append("no IP address")

    status = host.find("status")
    if status is None or not status.get("state"):
        problems.append("no host status")

    # <times> is the last element nmap writes for a host: if it is missing the entry may be cut off.
    # Only relevant when the run has no end marker: nmap omits <times> when it has no RTT
    # measurement (e.g. a root ping scan of 127.0.0.1 -> reason "localhost-response")
    if not run_finished and host.find("times") is None:
        problems.append("entry is incomplete (cut off)")

    for port in host.findall("ports/port"):
        if to_int(port.get("portid")) is None or not port.get("protocol") or port.find("state") is None:
            problems.append(f"malformed port entry at line {port.sourceline}")

    return problems


def get_host_ip(host: etree._Element) -> str | None:
    for address_type in IP_ADDRESS_TYPES:
        for address in host.findall("address"):
            if address.get("addrtype") == address_type and address.get("addr"):
                return address.get("addr")
    return None


def get_host_timestamp(host: etree._Element, run_info: dict[str, JSON]) -> str:
    host_time = epoch_to_iso(to_int(host.get("endtime"))) or epoch_to_iso(to_int(host.get("starttime")))
    if host_time is not None:
        return host_time
    if isinstance(run_info["start"], str):
        return run_info["start"]
    return utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def build_event(host: etree._Element, run_info: dict[str, JSON]) -> dict[str, JSON]:
    problems = validate_host(host, run_info["finished"] is True)

    payload: JSON = {}
    try:
        payload = parse_host_payload(host, run_info)
    except Exception as e:
        problems.append(f"payload could not be parsed: {e}")

    has_error = len(problems) > 0
    return {
        "metadata": {
            "event_id": str(uuid.uuid4()),
            "timestamp": get_host_timestamp(host, run_info),
            "tool": "nmap",
            "event_type": "scan",
            "severity": "info",
        },
        "network": {
            "source_ip": None,
            "source_port": None,
            "destination_ip": get_host_ip(host),
            "destination_port": None,
        },
        "payload": payload,
        "error": {
            "has_error": has_error,
            "message": "Invalid host entry: " + "; ".join(problems) if has_error else None,
            "raw_log": etree.tostring(host, encoding="unicode") if has_error else None,
        },
    }


#* ___ Payload ___
def parse_host_payload(host: etree._Element, run_info: dict[str, JSON]) -> dict[str, JSON]:
    status = host.find("status")
    addresses = {address.get("addrtype"): address for address in host.findall("address")}
    mac = addresses.get("mac")
    ports = [parse_port(port) for port in host.findall("ports/port")]
    os_matches = [parse_os_match(match) for match in host.findall("os/osmatch")]
    best_os_match = os_matches[0] if len(os_matches) > 0 else None
    os_fingerprint = host.find("os/osfingerprint")
    uptime = host.find("uptime")
    distance = host.find("distance")
    times = host.find("times")

    open_port_numbers: list[int] = []
    for port in host.findall("ports/port"):
        port_number = to_int(port.get("portid"))
        port_state = port.find("state")
        if port_number is not None and port_state is not None and port_state.get("state") == "open":
            open_port_numbers.append(port_number)
    open_ports: list[JSON] = [port_number for port_number in sorted(open_port_numbers)]

    return {
        "scan_status": status.get("state") if status is not None else None,
        "status_reason": status.get("reason") if status is not None else None,
        "status_reason_ttl": to_int(status.get("reason_ttl")) if status is not None else None,
        "ipv4_address": addresses["ipv4"].get("addr") if "ipv4" in addresses else None,
        "ipv6_address": addresses["ipv6"].get("addr") if "ipv6" in addresses else None,
        "mac_address": mac.get("addr") if mac is not None else None,
        "mac_vendor": mac.get("vendor") if mac is not None else None,
        "hostnames": [
            {"name": hostname.get("name"), "type": hostname.get("type")}
            for hostname in host.findall("hostnames/hostname")
        ],
        "open_ports": open_ports,
        "ports": ports,
        "extraports": [parse_extraports(extraports) for extraports in host.findall("ports/extraports")],
        "os_detected": cast(dict[str, JSON], best_os_match)["name"] if best_os_match is not None else None,
        "os_accuracy": cast(dict[str, JSON], best_os_match)["accuracy"] if best_os_match is not None else None,
        "os_matches": os_matches,
        "os_ports_used": [
            {"state": used.get("state"), "protocol": used.get("proto"), "port": to_int(used.get("portid"))}
            for used in host.findall("os/portused")
        ],
        "os_fingerprint": os_fingerprint.get("fingerprint") if os_fingerprint is not None else None,
        "uptime_seconds": to_int(uptime.get("seconds")) if uptime is not None else None,
        "last_boot": uptime.get("lastboot") if uptime is not None else None,
        "distance_hops": to_int(distance.get("value")) if distance is not None else None,
        "tcp_sequence": parse_attributes(host.find("tcpsequence")),
        "ip_id_sequence": parse_attributes(host.find("ipidsequence")),
        "tcp_ts_sequence": parse_attributes(host.find("tcptssequence")),
        "host_scripts": [parse_script(script) for script in host.findall("hostscript/script")],
        "traceroute": parse_traceroute(host.find("trace")),
        "times": {
            "srtt_microseconds": to_int(times.get("srtt")),
            "rttvar_microseconds": to_int(times.get("rttvar")),
            "timeout_microseconds": to_int(times.get("to")),
        } if times is not None else None,
        "host_scan_start": epoch_to_iso(to_int(host.get("starttime"))),
        "host_scan_end": epoch_to_iso(to_int(host.get("endtime"))),
        "scan": run_info,
    }


def parse_attributes(element: etree._Element | None) -> JSON:
    if element is None:
        return None
    return {str(key): str(value) for key, value in element.attrib.items()}


def parse_port(port: etree._Element) -> JSON:
    state = port.find("state")
    service = port.find("service")
    return {
        "port": to_int(port.get("portid")),
        "protocol": port.get("protocol"),
        "state": state.get("state") if state is not None else None,
        "reason": state.get("reason") if state is not None else None,
        "reason_ttl": to_int(state.get("reason_ttl")) if state is not None else None,
        "service": {
            "name": service.get("name"),
            "product": service.get("product"),
            "version": service.get("version"),
            "extra_info": service.get("extrainfo"),
            "os_type": service.get("ostype"),
            "device_type": service.get("devicetype"),
            "hostname": service.get("hostname"),
            "tunnel": service.get("tunnel"),
            "method": service.get("method"),
            "confidence": to_int(service.get("conf")),
            "cpe": [cpe.text for cpe in service.findall("cpe") if cpe.text],
        } if service is not None else None,
        "scripts": [parse_script(script) for script in port.findall("script")],
    }


def parse_extraports(extraports: etree._Element) -> JSON:
    return {
        "state": extraports.get("state"),
        "count": to_int(extraports.get("count")),
        "reasons": [
            {
                "reason": reason.get("reason"),
                "count": to_int(reason.get("count")),
                "protocol": reason.get("proto"),
                "ports": reason.get("ports"),
            }
            for reason in extraports.findall("extrareasons")
        ],
    }


def parse_os_match(match: etree._Element) -> JSON:
    return {
        "name": match.get("name"),
        "accuracy": to_int(match.get("accuracy")),
        "classes": [
            {
                "type": os_class.get("type"),
                "vendor": os_class.get("vendor"),
                "family": os_class.get("osfamily"),
                "generation": os_class.get("osgen"),
                "accuracy": to_int(os_class.get("accuracy")),
                "cpe": [cpe.text for cpe in os_class.findall("cpe") if cpe.text],
            }
            for os_class in match.findall("osclass")
        ],
    }


def parse_script(script: etree._Element) -> JSON:
    return {
        "id": script.get("id"),
        "output": script.get("output"),
        "data": parse_script_data(script),
    }


def parse_script_data(element: etree._Element) -> JSON:
    # NSE structured output: <elem key="..">value</elem> and nested <table key="..">
    keyed: dict[str, JSON] = {}
    unkeyed: list[JSON] = []
    for child in element:
        value: JSON
        if child.tag == "elem":
            value = child.text
        elif child.tag == "table":
            value = parse_script_data(child)
        else:
            continue

        key = child.get("key")
        if key is None:
            unkeyed.append(value)
        else:
            keyed[key] = value

    if len(keyed) == 0 and len(unkeyed) > 0:
        return unkeyed
    if len(unkeyed) > 0:
        keyed["_values"] = unkeyed
    return keyed


def parse_traceroute(trace: etree._Element | None) -> JSON:
    if trace is None:
        return None
    return {
        "port": to_int(trace.get("port")),
        "protocol": trace.get("proto"),
        "hops": [
            {
                "ttl": to_int(hop.get("ttl")),
                "ip": hop.get("ipaddr"),
                "rtt_ms": to_float(hop.get("rtt")),
                "host": hop.get("host"),
            }
            for hop in trace.findall("hop")
        ],
    }


#* ___ Atomic writing ___
def write_json_atomic(path: str, data: JSON) -> None:
    """temp file in the same directory -> fsync -> rename -> fsync directory.
    os.replace is atomic on POSIX, so readers (and a power cut) only ever see
    the complete file or no file at all."""
    directory = os.path.dirname(os.path.abspath(path))
    file_descriptor, temp_path = tempfile.mkstemp(dir=directory, prefix=TEMP_FILE_PREFIX, suffix=TEMP_FILE_SUFFIX)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_path)
        raise
    fsync_directory(directory)


def fsync_directory(directory: str) -> None:
    # makes the rename itself durable
    directory_descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_descriptor)
    finally:
        os.close(directory_descriptor)


def remove_stale_temp_files(directory: str) -> None:
    # leftovers of a previous run that was cut off before the rename
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_file() and entry.name.startswith(TEMP_FILE_PREFIX) and entry.name.endswith(TEMP_FILE_SUFFIX):
                with contextlib.suppress(OSError):
                    os.unlink(entry.path)


#* __________ Main loop __________
def request_stop(signal_number: int, _frame: object) -> None:
    log.info("Received %s. Stopping", signal.Signals(signal_number).name)
    STOP.set()


def main() -> int:
    # UTC + 0 for everything this process (and nmap) does
    os.environ["TZ"] = "UTC"
    time.tzset()
    setup_logging()
    _ = signal.signal(signal.SIGTERM, request_stop)
    _ = signal.signal(signal.SIGINT, request_stop)

    log.info("nmap container started")
    last_run: datetime | None = None

    while not STOP.is_set():
        fingerprint = config_fingerprint()
        config = load_config()

        # scan enabled? no -> watch config file
        if not config["scan"]:
            log.info("Scanning is disabled. Watching the configuration file for changes")
            if RUN_ONCE:
                break
            _ = wait_until(None, fingerprint)
            continue

        now = utc_now()
        due = next_run_time(config, last_run, now)
        if due > now and not RUN_ONCE:
            log.info("Next scan at %s", due.strftime("%Y-%m-%dT%H:%M:%SZ"))
            if wait_until(due, fingerprint) or STOP.is_set():
                continue  # config changed: reload and recalculate the next run

        last_run = utc_now()
        try:
            succeeded = run_scan_cycle(config)
            log.info("Scan cycle %s", "succeeded" if succeeded else "finished with errors")
        except Exception:
            log.exception("Unexpected error during the scan cycle")

        if RUN_ONCE:
            break

    log.info("nmap container stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
