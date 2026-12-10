import pytest

import nmapscript


def approve(flags: list) -> list[str]:
    return nmapscript.approve_flags(flags, nmapscript.APPROVED_FLAGS, nmapscript.APPROVED_FLAGS_WITH_ARGUMENTS)


def approve_ping(flags: list) -> list[str]:
    return nmapscript.approve_flags(
        flags, nmapscript.APPROVED_PING_SCAN_FLAGS, nmapscript.APPROVED_PING_SCAN_FLAGS_WITH_ARGUMENTS
    )


# ___ targets ___
@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("  10.0.0.5 \n", "10.0.0.5"),
        ("192.168.1.77/24", "192.168.1.0/24"),  # host bits are normalised away
        ("10.0.0.0/16", "10.0.0.0/16"),  # exactly MAX_HOSTS_PER_TARGET
        ("::1", "::1"),
        ("2001:DB8::1", "2001:db8::1"),
        ("fe80::/120", "fe80::/120"),
    ],
)
def test_valid_targets(target, expected):
    assert nmapscript.clean_target(target) == expected


@pytest.mark.parametrize(
    "target",
    [
        "",
        "   ",
        "-oN /tmp/x",
        "-iL/etc/passwd",
        "127.0.0.1; rm -rf /",
        "127.0.0.1 && id",
        "$(id)",
        "`id`",
        "localhost",
        "example.com",
        "10.0.0.1-20",  # nmap range syntax is not supported
        "10.0.0.*",
        "256.0.0.1",
        "10.0.0.0/33",
        "10.0.0.0/15",  # too many addresses
        "0.0.0.0/0",
        "2001:db8::/64",
        "127.0.0.1\n-oN",
    ],
)
def test_invalid_targets_are_rejected(target):
    assert nmapscript.clean_target(target) is None


def test_targets_deduplicated_and_non_strings_skipped():
    assert nmapscript.approve_targets(["10.0.0.1", 10, None, "10.0.0.1", " 10.0.0.1", "10.0.0.0/24"]) == [
        "10.0.0.1",
        "10.0.0.0/24",
    ]


def test_target_list_with_only_invalid_entries_is_invalid():
    assert nmapscript.validate_targets(["nope"]) is None
    assert nmapscript.validate_targets("127.0.0.1") is None  # a bare string is not a list


# ___ flags ___
def test_approved_flags_pass():
    assert approve(["-T4", "-A", "-v"]) == ["-T4", "-A", "-v"]


@pytest.mark.parametrize(
    "flag",
    [
        "-oN /etc/passwd",
        "-oN",
        "--script=vuln",
        "--script",
        "-iL",
        "--datadir=/tmp",
        "-T4 -oN x",
        "-T4;id",
        "-p 22",  # needs "="
        "-p",
        "-p=",
        "-p=22;id",
        "-p=99999",  # out of port range
        "-p=65536",
        "-p=90-80",  # reversed range
        "-p=22,70000",
        "-p=X:22",
        "--max-rate=0",
        "--max-rate=0.0",
        "--max-rate=-1",
        "--max-rate=1e9",
        "--max-rate=fast",
        "-t4",
    ],
)
def test_unapproved_flags_are_rejected(flag):
    assert approve([flag]) == []


@pytest.mark.parametrize(
    ("flag", "expected"),
    [
        ("-p=22", ["-p", "22"]),
        ("-p=22,80,443", ["-p", "22,80,443"]),
        ("-p=1-65535", ["-p", "1-65535"]),
        ("-p=0", ["-p", "0"]),
        ("-p=T:22,U:53,S:1-10", ["-p", "T:22,U:53,S:1-10"]),
        ("--max-rate=100", ["--max-rate", "100"]),
        ("--max-rate=0.5", ["--max-rate", "0.5"]),
    ],
)
def test_flags_with_arguments_are_split(flag, expected):
    assert approve([flag]) == expected


def test_duplicate_flags_are_skipped():
    assert approve(["-T4", "-T4", "-p=22", "-p=80"]) == ["-T4", "-p", "22"]


def test_non_string_flags_are_skipped():
    assert approve([4, None, ["-A"], "-A"]) == ["-A"]


def test_ping_scan_flags_are_restricted():
    assert approve_ping(["-T4", "-A", "-p=22", "--max-rate=50", "-sU"]) == ["-T4", "--max-rate", "50"]


def test_flags_must_be_a_list():
    assert nmapscript.validate_flags("-T4") is None
    assert nmapscript.validate_flags([]) == []


# ___ log injection ___
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a\nb", "a\\nb"),
        ("a\r\nINFO fake", "a\\r\\nINFO fake"),
        ("\x1b[31mred", "\\u001b[31mred"),
        ("tab\there", "tab\\there"),
        ("line sep", "line\\u2028sep"),
        ("normal text", "normal text"),
    ],
)
def test_neutralize(text, expected):
    assert nmapscript.neutralize(text) == expected
