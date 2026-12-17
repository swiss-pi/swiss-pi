# CONTEXT — Swiss-Pi SOC

> Snapshot of a running Raspberry Pi 5 security-lab box. Every value below was
> read from the live device on **2026-12-16 20:15 UTC** (uptime 1d 04h 40m),
> not transcribed from notes. Where something is derived or unverified it says so.
>
> Feed this file to a model to ask questions about the system. It describes
> what exists and why; it is not a task list.

---

## 1. What this machine is

A Raspberry Pi 5 running Alpine Linux in **diskless** mode, hosting two
containerised services: an nmap network scanner and a React dashboard that
displays its results. Purpose is an affordable, portable SOC lab for scanning
a home LAN.

- **Board:** Raspberry Pi 5 Model B Rev 1.1, aarch64, 8 GB
- **OS:** Alpine Linux 3.24.4, kernel `6.18.60-0-rpi`
- **Hostname:** `swiss-pi`
- **Package count:** 93

Diskless means the root filesystem is a read-only squashfs image rebuilt from
scratch on every boot. Nothing written to `/etc` or `/root` survives a reboot
unless it is committed to a backup archive (`lbu commit`) stored on the boot
partition. This is the single most important fact about operating this machine
and the source of most of its quirks.

---

## 2. Storage layout

One 115,343,360,000-byte SD card, MBR partition table, disk identifier
`0x3c809ab2`, 512-byte sectors.

| Partition | Device | Start (sectors) | Size (sectors) | FS | Label | UUID |
|---|---|---|---|---|---|---|
| 1 | `mmcblk0p1` | 2048 | 112,637,952 | vfat | `ALPINE` | changes each reformat |
| 2 | `mmcblk0p2` | 112,640,000 | 112,640,000 | ext4 | `DOCKER` | `4d449afb-a657-4c6d-b1af-48155073d679` |

- **p1 (ALPINE)** holds the boot firmware, kernel, initramfs, the local apk
  repository, and the config backup archive `swiss-pi.apkovl.tar.gz`. Currently
  221 MB used of 53.7 GB.
- **p2 (DOCKER)** holds Docker's data-root and all persistent runtime data.
  Currently 1.5 GB used of 52.6 GB (3%).
- **The p2 UUID must never change.** Docker's data-root is mounted by UUID.
  A reformat that assigns a new UUID silently breaks the mount.

`/etc/fstab` entry: `LABEL=ALPINE /media/LABEL=ALPINE vfat noauto,rw 0 0`

p1 is deliberately `noauto` — it is mounted by the initramfs at boot and by
`lbu` on demand, not by fstab.

### What lives on p2 (`/mnt/docker`)

| Path | Contents |
|---|---|
| `docker/` | Docker data-root (images, containers, volumes, overlayfs) |
| `nmap-config/` | `nmap.json` (active scanner config), `nmap.lastknowngood.json` |
| `nmap-data/output/` | Scan results, one JSON file per host per scan. **134 files present.** |
| `nmap-data/logs/` | Scanner logs |
| `nmap-data/work/` | Scanner working directory |
| `tailscale-state/` | Tailscale node identity and credentials |
| `var-log/` | Persistent `/var/log`, bind-mounted over the tmpfs version |
| `apk-signing/` | Private key used to sign the local package index |

---

## 3. Packages and versioning

Alpine 3.24, `apk` reads three repositories, in this order:

```
/media/LABEL=ALPINE/apks                        <- LOCAL, used at boot
http://mirror.alwyzon.net/alpine/v3.24/main
http://mirror.alwyzon.net/alpine/v3.24/community
```

The local repository on p1 is **not optional**. At boot the initramfs
installs every package listed in `/etc/apk/world` before any network is up,
so it can only use what is physically on the card.

**Installed from `/etc/apk/world` (14 entries, 93 packages resolved):**

```
abuild  alpine-base  busybox-mdev-openrc  chrony  docker
docker-cli-compose  e2fsprogs  e2fsprogs-extra  ifupdown-ng-wifi
iw  openssh  openssl  tailscale  wpa_supplicant
```

Key versions: Docker 29.9.3, Compose plugin 5.7.2, Tailscale 1.98.10,
nmap 7.98, musl aarch64.

**`abuild` is in `world` on purpose.** It provides `abuild-sign`, needed to
sign the local package index. Trade-off: build tooling ships on every device.

`podman-docker` is also present (installed as a dependency), which shadows the
`docker` command name in some contexts. Docker Engine is the real runtime.

---

## 4. Services

OpenRC, runlevel `default`:

| Service | State | Notes |
|---|---|---|
| `networking` | started | DHCP, `rc_need="wpa_supplicant"` |
| `sshd` | started | key-only auth, see §6 |
| `docker` | started | `need sysfs cgroups net chronyd` — clock BEFORE docker |
| `tailscale` | started | node `swiss-pi` |
| `chronyd` | started | NTP, currently stratum 3, sub-ms offset |
| `crond` | started | |
| `acpid` | started | |
| `wpa_supplicant` | **failed** | see §9 — WiFi is not in use |

`cgroup2` is mounted at `/sys/fs/cgroup`, cgroup driver `cgroupfs`.

**Boot ordering matters.** `/etc/init.d/docker` was patched to include
`chronyd` in its `need` list. Without it dockerd starts ~31 s into boot,
before NTP corrects the clock, and containers get `StartedAt` of 1970 — visible
as "Up 56 years" in `docker ps`.

**Persistent `/var/log`** is set up in `/etc/init.d/bootmisc`'s `start_pre()`,
which runs before anything writes logs. It bind-mounts p2's `var-log`
directory over `/var/log`. Verified across reboots.

---

## 5. Containers

Two containers, both started by Docker Compose (project name `features`,
Compose 5.7.2). Both have `restart: unless-stopped` and survive reboot.

### `nmap-scanner` — image `nmap-container:arm64` (620 MB)

- Network: host mode, with `NET_RAW` and `NET_ADMIN` capabilities
- Bind mounts: config (ro), output/logs/work (rw), all under `/mnt/docker/`
- No CLI arguments; driven by environment variables and a config file polled
  every 5 seconds
- Writes **one JSON event per host per scan** to `/app/output`

Active config, `/mnt/docker/nmap-config/nmap.json`:

```json
{
  "scan": true,
  "mode": "interval",
  "interval_seconds": 3600,
  "schedule": [],
  "target": ["192.168.1.0/24"],
  "flags": ["-T4", "-sn"],
  "ping-scan-flags": [],
  "timeout": -1
}
```

Note: `-sn` is a **ping sweep only** — it discovers live hosts and their MAC
vendors but does **not** enumerate ports or services. Earlier versions of this
machine ran `-sV -O -T4 -F --version-light`. If port or version data is expected
and absent, this config is why.

### `swiss-pi-dashboard` — image `swiss-pi-dashboard:arm64` (103 MB)

- Port mapping: `0.0.0.0:8080 -> 80/tcp`
- Bind mount: `/mnt/docker/nmap-data/output` -> `/usr/share/nginx/nmap` (ro)
- Stack: React 19 + react-router-dom 7 (history mode) + Vite 8, served by nginx
- Healthcheck present, currently healthy
- Routes `/`, `/nmap`, `/login`; API at `/api/scans/` is nginx `autoindex`
  returning a JSON listing of the event directory

nginx runs as `user root` deliberately. Scanner output files are mode `0600`
owned by root; nginx workers running as `nginx` return 403 on every event.

### Known gap: the compose source is missing

Docker's metadata still records `com.docker.compose.project.config_files =
/opt/swiss-pi-development/features/docker-compose.yml`, but **that directory no
longer exists** (`/opt` contains only `containerd`). It was never committed to
the boot archive. The running containers are unaffected — they run from their
built images — but `docker compose up --build` cannot currently be run, and the
stack cannot be rebuilt or recreated until the source is restored (it is
available from GitHub; see §10).

---

## 6. Access and authentication

### Network addresses

| Interface | Address | Notes |
|---|---|---|
| `eth0` | `192.168.1.225/24` | DHCP on home LAN; **this changes between networks** |
| `tailscale0` | `100.109.198.96/32` | stable, reachable from anywhere on the tailnet |
| `docker0` | `172.17.0.1/16` | |
| `br-10a47bf741d4` | `172.18.0.1/16` | compose network |

### Listening ports

| Port | Bind | Process |
|---|---|---|
| 22 | `0.0.0.0` and `::` | sshd |
| 8080 | `0.0.0.0` and `::` | docker-proxy -> dashboard |
| 37105 | `100.109.198.96` | tailscaled (WireGuard) |

### SSH

- `PermitRootLogin prohibit-password` — root logs in **by key only**
- `PasswordAuthentication no` — passwords refused entirely
- Root's password field in `/etc/shadow` is **empty**; there is no usable password
- `AuthorizedKeysFile .ssh/authorized_keys`, mode `600`, in `/root/.ssh/`

Two keys authorised (2026-12-16):

```
SHA256:f/ENBWeme+E3t8jX+rxy7Wbp1JQ+om2RN82veyq22HY  leonb@LeonsLaptop
SHA256:Uor96tNyJuRgYmfp8djOGL9ETzU0HPISM+V0ao6dhC0  falkenkralle@Nexus
```

Every authorised key gets **root**, with no separate accounts, no per-user
audit trail, and no way to revoke one person without editing the shared file.
Access requires two independent gates: tailnet membership *and* a key in
`authorized_keys`.

Host keys are **excluded from releases** and regenerate on every reflash, so
clients see a changed fingerprint after each restore and need `ssh-keygen -R`.

---

## 7. Persistence model

`lbu` (Alpine's local backup utility) snapshots a configured set of paths into
`/media/LABEL=ALPINE/swiss-pi.apkovl.tar.gz`, which the initramfs unpacks at
boot.

`/etc/lbu/lbu.conf`:

```
DEFAULT_CIPHER=aes-256-cbc
LBU_MEDIA=LABEL=ALPINE
BACKUP_LIMIT=3
```

Explicit include list (`/etc/lbu/include`):

```
/usr/local/bin
/etc/init.d/docker
```

`/root` and `/etc` are covered by default and do not need to appear in that
list.

Behaviour worth knowing, all verified:

- `lbu commit -d` **replaces** the apkovl. Plain `lbu commit` refuses when an
  apkovl already exists and exits 0 having done nothing.
- Backups are encrypted with `aes-256-cbc`.
- `lbu status` shows pending changes; a non-zero exit means the system has
  diverged from the committed archive.
- Files under `/mnt/docker` are **never** covered by lbu. Persistent data there
  survives because it lives on p2, not because lbu protects it.
- Host keys and `resolv.conf` reappear in `lbu status` after every boot,
  because both are regenerated. Harmless.

---

## 8. Data flow

```
nmap binary in container
        |
        v
/mnt/docker/nmap-data/output/<uuid>.json      one file per host per scan
        |                                        (bind-mounted read-only
        v                                         into the dashboard)
nginx autoindex at /api/scans/  ---JSON--->  React app fetches listing,
                                             then each file, groups events
                                             into scans by timestamp proximity
                                             (~120 s window), dedupes per host,
                                             renders at /nmap
```

### Event schema (observed, not inferred)

```json
{
  "metadata": {
    "event_id": "06fdd92d-...",
    "timestamp": "2026-12-16T21:40:31Z",
    "tool": "nmap", "event_type": "scan", "severity": "info"
  },
  "network": { "source_ip": null, "destination_ip": "192.168.1.83", ... },
  "payload": {
    "scan_status": "up",
    "status_reason": "arp-response",
    "ipv4_address": "192.168.1.83",
    "mac_address": "F0:D7:93:E9:78:D4",
    "mac_vendor": "Apple",
    "hostnames": [ { "name": "...", "type": "PTR" } ],
    "open_ports": [], "ports": [], "extraports": [],
    "os_detected": null, "os_accuracy": null
  },
  "scan": { "nmap_version": "...", "arguments": "...", ... }
}
```

Critical detail for anyone querying this data: **events from one scan do not
share a timestamp.** Each host event carries the timestamp of when *that host*
finished, so they differ by seconds. Grouping by exact timestamp equality
yields one "scan" per host. The dashboard groups by proximity instead.

`severity` in the metadata is always `"info"` — the scanner does not assign
risk. Any risk classification is the dashboard's own policy, derived from open
port numbers, never from `service.product` (which is frequently null even when
`-sV` runs).

---

## 9. Known limitations and gotchas

**WiFi is configured but not working.** `wpa_supplicant` is in the `failed`
state. The machine is on wired `eth0`. The config for an iPhone hotspot exists
but has not been validated recently. Do not assume WiFi works.

**Scan flags are ping-only.** `-sn` means no port data. `os_detected` and
`open_ports` will be empty/null until the flags are widened. A full port scan
with `-p-` multiplies cycle time substantially; `estimate_timeout` currently
computes 200 s per device.

**`apk search --repository <path>` is misleading.** It silently falls back to
the network and will list packages that are *not* in the local index. To test
what the on-card repository actually contains, use
`apk --no-network --repositories-file <file>`.

**The local package index can go stale.** `apk` reads
`apks/aarch64/APKINDEX.tar.gz`, not the directory. A `.apk` copied in without
regenerating the index is invisible to the boot initramfs — and the boot still
prints "Installing packages to root filesystem: ok." while silently installing
a subset. This caused a release to boot with 74 of 93 packages.

**Metapackages are real packages.** `docker`, `alpine-base` etc. have zero
install size and exist only to pull dependencies, but apk resolves them by
their own name. They need their own (tiny) `.apk` in the repository, in the
index, or `world` cannot be satisfied.

**The signing key lives on p2 and is wiped by a reflash.** After any restore,
`abuild-sign` fails until the key is restored. Backed up outside the machine.

**Do not trust `command -v` immediately after `apk add`** — PATH updates and
package installation can race under some invocation modes.

---

## 10. Rebuilding this machine

Releases are archives built on the Pi and stored in three places:

- Fedora box: `/srv/release/<version>/`
- Windows laptop: `Projects/swiss-pi/Notes/OS/release/<version>/`
- Pi itself: `/mnt/docker/build/release/<version>/` *(currently empty — this
  card's p2 holds no build output)*

Current known-good release: **0.1.12**, verified by a full flash test
(boots with 93 packages, both containers up, dashboard 200).

Each release contains `swiss-pi-boot-<ver>.tar.gz` (p1 contents including the
package repository), `swiss-pi.apkovl-<ver>.tar.gz` (sanitised config overlay),
`manifest.json` and `restore.md`.

A release carries **no secrets**: no SSH host keys, no WiFi PSK, no Tailscale
state, no root password. The SSH public key is injected into the archive at
flash time.

Source of truth for code: `https://github.com/swiss-pi/swiss-pi`, branch
`development`. The nmap and dashboard sources are under `features/`.

---

## 11. Environment quirks of the operator's machines

Not about the Pi, but relevant if you are driving it remotely.

- The Windows laptop's `terminal` runs bash via git-bash/MSYS, not PowerShell.
  MSYS path translation is disabled: native tools need `C:/...` style paths.
- The laptop holds **one** SSH key, `~/.ssh/id_ed25519_pi`, with **no
  passphrase**. It is the key authorised on the Pi.
- The Fedora box is reachable as `hermes-agent@192.168.1.69` and has
  passwordless root (`sudo -n`). It is used for imaging and flashing the SD
  card. Its card reader is `/dev/sdb`; `/dev/sda` is a separate 447 GB data
  disk that must never be written to.
- Windows `ping` uses `-n`, not `-c`.

---

## 12. How to check the machine is healthy

```sh
# packages complete?
apk info | wc -l                       # expect 93
for p in $(grep -v '^#' /etc/apk/world); do
  apk info -e "$p" >/dev/null 2>&1 || echo "MISSING: $p"
done

# services
rc-service docker status; rc-service tailscale status

# containers
docker ps                              # expect 2, dashboard healthy
wget -qO- --server-response http://127.0.0.1:8080/nmap 2>&1 | grep HTTP/

# data flowing?
ls /mnt/docker/nmap-data/output/*.json | wc -l

# config persisted?
lbu status                             # host keys/resolv.conf are expected noise
```

A healthy machine answers 200 on `/nmap` and `/api/scans/`, has two running
containers, and has `nmap-scanner` logging a future "Next scan at" timestamp.
