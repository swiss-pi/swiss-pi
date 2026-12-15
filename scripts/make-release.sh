#!/bin/sh
# make-release.sh - baut ein schluessel- und passwortfreies Release der
# Swiss-Pi-Konfiguration zum Wiederherstellen auf einem fremden Pi.
#
# Laeuft AUF dem Pi als root. Wird vom Laptop nach /tmp kopiert (die
# Skripte werden versioniert, aber der Pi braucht keinen Git-Zugang).
#
#   sh /tmp/make-release.sh 0.1
#
# Ergebnis in /mnt/docker/build/release/<version>/:
#   swiss-pi-boot-<version>.tar.gz     Boot-Partition (Kernel, dtbs, modloop)
#   swiss-pi-config-<version>.tar.gz   sanitisiertes Konfig-Overlay
#   manifest.json                      SHA256, Versionen, Quell-Commit
#   restore.md                         generierte Wiederherstellungsanleitung
#
# Nichts wird hochgeladen. Das gh-Kommando steht am Ende in der Ausgabe.

set -eu

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
    echo "usage: $0 <version>   z. B. $0 0.1" >&2
    exit 1
fi

MEDIA="/media/LABEL=ALPINE"
WORK="/tmp/make-release.$$"
OUT="/mnt/docker/build/release/$VERSION"

log() { printf '==> %s\n' "$*"; }
die() { printf 'FEHLER: %s\n' "$*" >&2; exit 1; }

trap 'rm -rf "$WORK"' EXIT INT TERM

# ---------------------------------------------------------------- Vorbedingungen
[ -f "$MEDIA/swiss-pi.apkovl.tar.gz" ] || die "kein apkovl unter $MEDIA - zuerst 'lbu commit -d'"
command -v sha256sum >/dev/null || die "sha256sum fehlt"

# Das laufende System muss gepinnt sein, sonst archivieren wir einen Zwischenstand.
log "pruefe auf nicht gespeicherte Aenderungen"
if [ -n "$(lbu status 2>/dev/null)" ]; then
    lbu status >&2
    die "lbu hat offene Aenderungen - 'lbu commit -d' ausfuehren, sonst weicht das Release vom System ab"
fi

mkdir -p "$WORK/overlay" "$WORK/boot" "$OUT"

# --------------------------------------------------------- Overlay (aus der Karte)
# Wichtig: aus dem committeten apkovl, NICHT aus dem laufenden Overlay. Das
# laufende /etc kann Aenderungen enthalten, die beim naechsten Commit verworfen
# werden - genau das ist schon einmal passiert.
log "entpacke das committete Overlay"
tar -xzf "$MEDIA/swiss-pi.apkovl.tar.gz" -C "$WORK/overlay"

[ -d "$WORK/overlay/etc" ] || die "Overlay enthaelt kein etc/"

# ------------------------------------------------------------ Secrets entfernen
# Diese Dateien kommen nicht ins Release - sie werden beim ersten Boot neu
# erzeugt oder sind nur fuer dieses eine Geraet bedeutsam:
#   ssh_host_*_key   sshd ruft beim Start 'ssh-keygen -A' auf
#   authorized_keys  gehoert dem Betreiber, nicht dem Release
#   wpa_supplicant.conf  enthaelt das WLAN-Passwort
log "entferne Geraete- und Zugangsgeheimnisse"
rm -f "$WORK/overlay"/etc/ssh/ssh_host_rsa_key \
      "$WORK/overlay"/etc/ssh/ssh_host_ecdsa_key \
      "$WORK/overlay"/etc/ssh/ssh_host_ed25519_key
rm -f "$WORK/overlay"/etc/ssh/ssh_host_rsa_key.pub \
      "$WORK/overlay"/etc/ssh/ssh_host_ecdsa_key.pub \
      "$WORK/overlay"/etc/ssh/ssh_host_ed25519_key.pub
rm -f "$WORK/overlay"/root/.ssh/authorized_keys
rm -f "$WORK/overlay"/etc/wpa_supplicant/wpa_supplicant.conf

# --------------------------------------------------------- root-Passwort leeren
# Der Hash des Betreibers darf nicht ins Release. root bekommt ein leeres
# Passwortfeld: 'passwd root' kann dann ohne alte Passwortabfrage gesetzt
# werden, und über SSH ist eine Anmeldung mit Passwort trotzdem nicht moeglich
# (PermitRootLogin prohibit-password in sshd_config).
if [ -f "$WORK/overlay/etc/shadow" ]; then
    log "leere den root-Hash in etc/shadow"
    awk -F: 'BEGIN{OFS=":"} $1=="root"{$2=""} {print}' \
        "$WORK/overlay/etc/shadow" > "$WORK/shadow.new"
    cat "$WORK/shadow.new" > "$WORK/overlay/etc/shadow"
    chmod 640 "$WORK/overlay/etc/shadow"
fi

# --------------------------------------------------------------- sshd absichern
SSHD="$WORK/overlay/etc/ssh/sshd_config"
[ -f "$SSHD" ] || die "sshd_config fehlt im Overlay"
if ! grep -qE '^[[:space:]]*PasswordAuthentication[[:space:]]+no' "$SSHD"; then
    printf '\n# Vom Release erzwungen: Passwortanmeldung ist aus, nur Schluessel.\nPasswordAuthentication no\n' >> "$SSHD"
fi

# ------------------------------------------------------- leere Verzeichnisse da
# Ohne authorized_keys-Verzeichnis scheitert der sshd nicht, aber der Nutzer
# soll die Datei anlegen koennen, ohne vorher mkdir zu brauchen.
mkdir -p "$WORK/overlay/root/.ssh"
chmod 700 "$WORK/overlay/root/.ssh"

# ------------------------------------------------------------------ Boot-Teil
log "sammle die Boot-Partition"
cd "$MEDIA"
COPYLIST="$WORK/bootfiles.txt"
: > "$COPYLIST"
# Kernel, Modloop, Initramfs und Bootloader - nur vorhandene Dateien listen.
for f in start4.elf bootcode.bin config.txt cmdline.txt usercfg.txt; do
    [ -f "$f" ] && echo "$f" >> "$COPYLIST"
done
# boot/ enthaelt Kernel, Modloop, Initramfs sowie System.map und config, deren
# Namen die Kernelversion tragen (z. B. System.map-6.18.60-0-rpi). Deshalb per
# Muster statt fester Namen - feste Namen uebersehen die Dateien stillschweigend.
if [ -d boot ]; then
    find boot -maxdepth 1 -type f \
        \( -name 'vmlinuz-rpi' -o -name 'modloop-rpi' -o -name 'initramfs-rpi' \
        -o -name 'System.map-*' -o -name 'config-*' \) >> "$COPYLIST"
fi
# Alle Device-Trees
find . -maxdepth 2 -name '*.dtb' -type f >> "$COPYLIST"
# Der Bootloader braucht overlays/ fuer die Standard-Huebe.
[ -d overlays ] && find overlays -type f >> "$COPYLIST"

# Das lokale apk-Repo MUSS mit. Im Diskless-Betrieb baut der Initramfs das
# Root-Dateisystem aus den Paketen in /etc/apk/world - und die erste Zeile in
# /etc/apk/repositories zeigt auf /media/LABEL=ALPINE/apks. Fehlt das
# Verzeichnis, meldet apk beim Boot trotzdem "Installing packages ... ok.",
# installiert aber praktisch nichts; /sysroot bekommt kein /sbin/init,
# switch_root scheitert und der Boot landet in der Recovery-Shell.
# Ohne Netz im Initramfs hilft auch kein Mirror.
if [ -d apks ]; then
    find apks -type f >> "$COPYLIST"
    log "  apk-Repo: $(find apks -type f | wc -l) Pakete"
else
    log "  WARNUNG: kein apks/ auf der Karte - das Release wird nicht booten"
fi

[ -s "$COPYLIST" ] || die "keine Boot-Dateien gefunden"
FILE_COUNT=$(wc -l < "$COPYLIST")
log "  $FILE_COUNT Boot-Dateien"
cd - >/dev/null

# ---------------------------------------------------------------- Index erneuern
# Der lokale Repo-Index (APKINDEX.tar.gz) muss ALLE Pakete in apks/ beschreiben,
# nicht nur die, die beim Anlegen des Repos da waren. Ein veralteter Index
# fuehrt dazu, dass der Initramfs beim Boot nur die alten Pakete installiert
# und "Installing packages to root filesystem: ok." meldet - ohne tailscale
# und docker. Ohne Neuindexierung ist das Release nicht bootfaehig.
#
# Signiert wird mit abuild-sign (Paket abuild): es signiert die .tar.gz mit
# RSA/SHA-1 und haengt die Signatur als eigenen gzip-Stream per abuild-tar --cut
# davor. Von Hand nachbauen funktioniert NICHT - abuild-tar --cut entfernt die
# tar-Abschlussbloecke, sonst ist das Ergebnis "file format is invalid".
log "indexiere das lokale Repo neu"
command -v apk >/dev/null || die "apk fehlt"
command -v abuild-sign >/dev/null || die "abuild-sign fehlt - 'apk add abuild' noetig"
command -v abuild-tar >/dev/null || die "abuild-tar fehlt - 'apk add abuild' noetig"

SIGNKEY="${APK_SIGN_KEY:-/root/apk-signing/swiss-pi.rsa}"
SIGNPUB="$SIGNKEY.pub"
[ -f "$SIGNKEY" ] || die "Signaturschluessel $SIGNKEY fehlt"
[ -f "$SIGNPUB" ] || die "oeffentlicher Schluessel $SIGNPUB fehlt"

APKDIR="$MEDIA/apks/aarch64"
ARCH=$(apk --print-arch)
( cd "$APKDIR" && apk index -o "$WORK/APKINDEX.unsigned.tar.gz" \
    --rewrite-arch "$ARCH" ./*.apk ) >/dev/null 2>&1 \
    || die "apk index fehlgeschlagen"

cp "$WORK/APKINDEX.unsigned.tar.gz" "$WORK/APKINDEX.signed.tar.gz"
abuild-sign -k "$SIGNKEY" -p "$SIGNPUB" "$WORK/APKINDEX.signed.tar.gz" >/dev/null 2>&1 \
    || die "abuild-sign fehlgeschlagen"

# Der neue Index muss in apks/ liegen, damit sowohl dieser Build als auch der
# Pi ihn liest. Vorher das Original sichern.
cp -p "$APKDIR/APKINDEX.tar.gz" "$WORK/APKINDEX.orig.tar.gz" 2>/dev/null || true
cp "$WORK/APKINDEX.signed.tar.gz" "$APKDIR/APKINDEX.tar.gz"

# Der oeffentliche Schluessel gehoert auf die Karte UND ins Karten-Overlay:
# die Karte, damit der Boot ihn schon hat; das Overlay, damit er nach
# 'lbu commit' auf dem Pi bleibt.
cp "$SIGNPUB" "$WORK/overlay/etc/apk/keys/$(basename "$SIGNPUB")"
chmod 644 "$WORK/overlay/etc/apk/keys/$(basename "$SIGNPUB")"
log "  Index neu gebaut und mit $(basename "$SIGNKEY") signiert"

# ---------------------------------------------------------------- Archive bauen
log "packe die Archive"
tar -czf "$OUT/swiss-pi-boot-$VERSION.tar.gz" -C "$MEDIA" -T "$COPYLIST"
tar -czf "$OUT/swiss-pi-config-$VERSION.tar.gz" -C "$WORK/overlay" .
# Zusaetzlich das fertige, sanitisierte apkovl unter dem Namen, den Alpine
# erwartet. Das Overlay direkt zu entpacken und neu zu packen scheitert unter
# Windows/macOS an den absoluten Symlinks - damit ist das Einsetzen ein cp.
tar -czf "$OUT/swiss-pi.apkovl-$VERSION.tar.gz" -C "$WORK/overlay" .

# --------------------------------------------------------------------- Pruefen
log "pruefe, dass keine Geheimnisse im Release stecken"
for A in swiss-pi-config swiss-pi.apkovl; do
    BAD=$(tar -tzf "$OUT/$A-$VERSION.tar.gz" \
          | grep -E 'ssh_host_.*_key|/authorized_keys|wpa_supplicant\.conf' || true)
    if [ -n "$BAD" ]; then
        echo "$BAD" >&2
        die "$A-$VERSION.tar.gz enthaelt noch Geheimnisse - abbrechen"
    fi
done
# shadow muss ein leeres Feld fuer root haben
SH=$(tar -xzOf "$OUT/swiss-pi-config-$VERSION.tar.gz" ./etc/shadow 2>/dev/null \
     || tar -xzOf "$OUT/swiss-pi-config-$VERSION.tar.gz" etc/shadow)
echo "$SH" | awk -F: '$1=="root"{ if ($2!="") { print "root-Hash nicht leer" > "/dev/stderr"; exit 1 } }' \
    || die "root-Hash wurde nicht geleert"

# Bootfaehigkeit pruefen - nicht nur warnen. Ein Release ohne diese Dateien
# bootet nicht, und der Fehler zeigt sich erst am Pi als Recovery-Shell.
log "pruefe, dass das Boot-Archiv vollstaendig ist"
BOOTLIST=$(tar -tzf "$OUT/swiss-pi-boot-$VERSION.tar.gz" | sed 's|^\./||')
for need in start4.elf bootcode.bin config.txt cmdline.txt \
            boot/vmlinuz-rpi boot/modloop-rpi boot/initramfs-rpi; do
    echo "$BOOTLIST" | grep -qx "$need" || die "Boot-Archiv: $need fehlt"
done
# Das apk-Repo ist Pflicht, nicht optional: ohne es kann der Initramfs das
# Root-Dateisystem nicht bauen (siehe Kommentar oben).
APKCOUNT=$(echo "$BOOTLIST" | grep -c '^apks/.*\.apk$' || true)
[ "$APKCOUNT" -gt 0 ] || die "Boot-Archiv: keine Pakete unter apks/ - Release waere nicht bootfaehig"
log "  $APKCOUNT Pakete im lokalen Repo"

# Jedes Paket aus /etc/apk/world muss aus dem Index im ARCHIV aufloesbar sein.
#
# Wichtig: nicht gegen das Live-Repo pruefen. Dieses Skript baut den Index
# vorher neu (Schritt oben), also waere die Pruefung immer erfolgreich - sie
# wuerde ihr eigenes Ergebnis testen. Genau das ist passiert: mit absichtlich
# veraltetem Index lief der Build trotzdem durch.
#
# Deshalb: das Boot-Archiv entpacken und apk mit den Paketen aus dem Archiv
# aufloesen. Was dort fehlt, fehlt auch auf dem Pi.
log "pruefe, dass world-Pakete aus dem ARCHIV aufloesbar sind"
ARCV="$WORK/arcverify"
mkdir -p "$ARCV"
tar -xzf "$OUT/swiss-pi-boot-$VERSION.tar.gz" -C "$ARCV" \
    apks/aarch64/APKINDEX.tar.gz >/dev/null 2>&1 \
    || die "APKINDEX fehlt im Boot-Archiv"
mkdir -p "$ARCV/apks/aarch64"
mv "$ARCV/apks/aarch64/APKINDEX.tar.gz" "$ARCV/idx.tar.gz"
mkdir -p "$ARCV/idxdir" && tar -xzf "$ARCV/idx.tar.gz" -C "$ARCV/idxdir" APKINDEX \
    || die "APKINDEX im Archiv nicht lesbar"

# Die im Archiv indizierten Paketnamen ziehen und mit world vergleichen.
INDEXED=$(grep '^P:' "$ARCV/idxdir/APKINDEX" | sed 's/^P://' | sort -u)
MISSING=""
for pkg in $(grep -v '^#' "$WORK/overlay/etc/apk/world"); do
    echo "$INDEXED" | grep -qx "$pkg" && continue
    # Metapaket? Dann muessen seine Abhaengigkeiten im Index sein. Dabei nur
    # echte Paketnamen pruefen: Eintraege wie so:libc.so.6, cmd:tar oder /bin/sh
    # sind Provides-Tokens, stehen nie als P: im Index und wuerden sonst als
    # "fehlendes Paket" gemeldet - die Meldung muss stimmen, nicht nur abbrechen.
    deps=$(awk -v p="$pkg" '$0=="P:"p{f=1} f&&/^$/{exit} f' /lib/apk/db/installed 2>/dev/null | sed -n 's/^D://p')
    if [ -n "$deps" ]; then
        bad=""
        for dep in $deps; do
            case "$dep" in
                so:*|cmd:*|/*) continue ;;   # Provides-Tokens, keine Pakete
            esac
            base=$(echo "$dep" | sed 's/[<>=~].*//')
            [ -z "$base" ] && continue
            echo "$INDEXED" | grep -qx "$base" || bad="$bad $base"
        done
        [ -z "$bad" ] && continue
        MISSING="$MISSING $pkg(deps:$bad)"
    else
        MISSING="$MISSING $pkg"
    fi
done
[ -z "$MISSING" ] || die "Index im Archiv kennt diese world-Pakete nicht:$MISSING"
log "  alle world-Pakete im Archiv-Index vorhanden ($(echo "$INDEXED" | wc -l) Pakete)"

# -------------------------------------------------------------------- Manifest
ALPINE=$(cat /etc/alpine-release)
KERNEL=$(uname -r)
BOOT_SHA=$(sha256sum "$OUT/swiss-pi-boot-$VERSION.tar.gz"   | cut -d' ' -f1)
CONF_SHA=$(sha256sum "$OUT/swiss-pi-config-$VERSION.tar.gz" | cut -d' ' -f1)
BOOT_SIZE=$(wc -c < "$OUT/swiss-pi-boot-$VERSION.tar.gz")
CONF_SIZE=$(wc -c < "$OUT/swiss-pi-config-$VERSION.tar.gz")
CONF_FILES=$(tar -tzf "$OUT/swiss-pi-config-$VERSION.tar.gz" | grep -v '/$' | wc -l)
APKOVL_SHA=$(sha256sum "$OUT/swiss-pi.apkovl-$VERSION.tar.gz" | cut -d' ' -f1)
APKOVL_SIZE=$(wc -c < "$OUT/swiss-pi.apkovl-$VERSION.tar.gz")
BUILT=$(date -u +%Y-%m-%dT%H:%M:%SZ)

cat > "$OUT/manifest.json" <<EOF
{
  "version": "$VERSION",
  "built_utc": "$BUILT",
  "hostname": "$(hostname)",
  "alpine_version": "$ALPINE",
  "kernel": "$KERNEL",
  "arch": "$(uname -m)",
  "assets": {
    "swiss-pi-boot-$VERSION.tar.gz":   { "sha256": "$BOOT_SHA", "bytes": $BOOT_SIZE },
    "swiss-pi-config-$VERSION.tar.gz": { "sha256": "$CONF_SHA", "bytes": $CONF_SIZE },
    "swiss-pi.apkovl-$VERSION.tar.gz": { "sha256": "$APKOVL_SHA", "bytes": $APKOVL_SIZE }
  },
  "config_files": $CONF_FILES,
  "secrets_removed": [
    "etc/ssh/ssh_host_rsa_key", "etc/ssh/ssh_host_ecdsa_key", "etc/ssh/ssh_host_ed25519_key",
    "etc/ssh/ssh_host_rsa_key.pub", "etc/ssh/ssh_host_ecdsa_key.pub", "etc/ssh/ssh_host_ed25519_key.pub",
    "root/.ssh/authorized_keys", "etc/wpa_supplicant/wpa_supplicant.conf"
  ],
  "root_password_hash": "cleared",
  "sshd_password_auth": "no"
}
EOF

# ------------------------------------------------------------------- restore.md
cat > "$OUT/restore.md" <<EOF
# Swiss-Pi $VERSION wiederherstellen

Ziel: ein fremder Pi 5 kommt nach dem Flashen und einer Ethernet-Verbindung
per SSH zugaenglich ans System. Passwort setzt sich jeder selbst.

## 1. Karte flashen

Alpine fuer Raspberry Pi (diskless, aarch64) auf die SD-Karte schreiben - die
Karte muss zwei Partitionen haben:

- p1, vfat, Label \`ALPINE\` (Boot)
- p2, ext4, Label \`DOCKER\` (Docker-Daten)

Ein reines \`dd\` des mitgelieferten Boot-Archivs genuegt \*\*nicht\*\*: p2 muss
existieren, sonst scheitert der Docker-Daten-Hook beim Start.

## 2. Boot-Dateien und Konfiguration einsetzen

p1 mounten (\`/media/<user>/ALPINE\`) und entpacken:

\`\`\`
tar -xzf swiss-pi-boot-$VERSION.tar.gz -C /pfad/zu/p1
\`\`\`

Das Boot-Archiv enthaelt neben Kernel und Device-Trees auch das Verzeichnis
\`apks/\`. **Das ist nicht optional.** Alpine baut im Diskless-Betrieb das
Root-Dateisystem beim Booten aus den Paketen, die in \`/etc/apk/world\`
stehen - die erste Zeile in \`/etc/apk/repositories\` zeigt auf
\`/media/LABEL=ALPINE/apks\`. Fehlt das Verzeichnis, meldet der Boot trotzdem
"Installing packages to root filesystem: ok.", installiert aber nichts; der
Kernel findet kein \`/sbin/init\` und landet in der Initramfs-Recovery-Shell.
Ohne Netz im Initramfs hilft auch der Mirror nicht.

Nach dem Entpacken pruefen:

\`\`\`
ls /pfad/zu/p1/apks/aarch64 | wc -l   # muss > 0 sein
\`\`\`

Apkovl einsetzen - am einfachsten das fertige Archiv verwenden:

\`\`\`
cp swiss-pi.apkovl-$VERSION.tar.gz /pfad/zu/p1/swiss-pi.apkovl.tar.gz
\`\`\`

Nur falls selbst entpackt werden soll: die Dateien im Overlay sind
ueberwiegend absolute Symlinks (\`/etc/init.d/...\`), deshalb auf dem Pi oder
in einem Linux-Terminal mit root arbeiten - unter macOS/Windows schlaegt das
Extrahieren fehl.

\`\`\`
sudo mkdir -p /tmp/apkovl
sudo tar -xzf swiss-pi-config-$VERSION.tar.gz -C /tmp/apkovl
sudo tar -czf /pfad/zu/p1/swiss-pi.apkovl.tar.gz -C /tmp/apkovl .
\`\`\`

Pruefen:

- p1/swiss-pi.apkovl.tar.gz vorhanden
- p1/boot/vmlinuz-rpi, modloop-rpi, initramfs-rpi vorhanden
- p1/config.txt, cmdline.txt, start4.elf vorhanden

## 3. Erster Start

Netzwerkkabel einstecken, Strom an. \`eth0\` bezieht per DHCP eine Adresse
(\`/etc/network/interfaces\` ist bereits auf dhcp konfiguriert).

Adresse im Router nachsehen oder per ARP suchen:

\`\`\`
arp -a | grep -i 2c:cf:67     # Raspberry-Pi-OUI
\`\`\`

## 4. Zugang herstellen: SSH-Schluessel auf die Karte

**Das ist der offizielle Weg.** Vor dem ersten Start, solange die Karte noch im
Rechner steckt, den eigenen oeffentlichen Schluessel in das apkovl legen. Danach
ist SSH sofort nach dem Boot per Schluessel erreichbar - ohne Konsole, ohne
Bildschirm, ohne Passwort.

Das Release liefert bewusst **keine** Schluessel und **keine** SSH-Hostkeys
mit: jeder Restore bekommt neue Hostkeys, und niemand erbt fremde Zugangsdaten.

### Schluessel einsetzen

p1 muss gemountet sein (\`/media/<user>/ALPINE\` bzw. \`/mnt/rp1\`):

\`\`\`sh
# 1. apkovl entpacken (als root, wegen der absoluten Symlinks)
sudo rm -rf /tmp/apkovl && sudo mkdir -p /tmp/apkovl
sudo tar -xzf /mnt/rp1/swiss-pi.apkovl.tar.gz -C /tmp/apkovl

# 2. Verzeichnis anlegen und den eigenen key eintragen
sudo install -d -m 700 /tmp/apkovl/root/.ssh
echo 'ssh-ed25519 AAAAC3... dein-key@rechner' | sudo tee /tmp/apkovl/root/.ssh/authorized_keys
sudo chmod 600 /tmp/apkovl/root/.ssh/authorized_keys

# 3. wieder einpacken - Dateiname muss genau so heissen
sudo rm -f /mnt/rp1/swiss-pi.apkovl.tar.gz
sudo tar -czf /mnt/rp1/swiss-pi.apkovl.tar.gz -C /tmp/apkovl .
sudo sync
\`\`\`

Pruefen:

\`\`\`sh
tar -tzf /mnt/rp1/swiss-pi.apkovl.tar.gz | grep authorized_keys
\`\`\`

Danach Karte in den Pi, Strom an, und:

\`\`\`sh
ssh -i <dein-key> root@<adresse>
\`\`\`

Passwortanmeldung bleibt aus (\`PasswordAuthentication no\`), auch nach dem
Setzen eines Passworts. Zugang gibt es nur per Schluessel.

### Fallback ohne Kartenzugriff: Konsole

Nur wenn kein Rechner zum Beschreiben der Karte zur Verfuegung steht.
Bildschirm + Tastatur oder seriell 115200 8N1:

\`\`\`sh
root        # leeres Passwort, wird ohne Rueckfrage akzeptiert
passwd root # Passwort setzen
\`\`\`

Achtung: solange kein Passwort gesetzt und kein Schluessel hinterlegt ist, hat
**jeder mit physischem Zugang zum Konsolport** eine Root-Shell ohne Passwort.
Der Schluessel-auf-Karte-Weg ist deshalb vorzuziehen.

## 5. Pakete installieren

Das Boot-Archiv bringt das lokale apk-Repo unter \`apks/\` mit (sonst waere der
Pi gar nicht bootfaehig, siehe Abschnitt 2). Damit laufen alle noetigen Pakete
offline - WLAN, Docker, chrony und Co. sind **nicht** im apkovl, nur die
Konfiguration verweist darauf.

Die Soll-Liste steht im Release: \`/etc/apk/world\`.

\`\`\`sh
apk update
for p in \$(grep -v '^#' /etc/apk/world); do apk add "\$p"; done
\`\`\`

Erwartet: 12 Eintraege in \`world\`, danach rund 79 Pakete
(\`apk info | wc -l\`).

Falls der lokale Pfad nicht greift, weil die Karte anders gemountet ist:

\`\`\`sh
for p in \$(grep -v '^#' /etc/apk/world); do
    apk add --no-cache --repository /media/LABEL=ALPINE/apks "\$p"
done
\`\`\`

Pruefen:

\`\`\`sh
command -v wpa_supplicant iw docker dockerd    # alle vorhanden?
rc-service docker status                       # sollte "started" sein
\`\`\`

Hinweis: Die Pakete kommen aus dem lokalen Repo auf der Karte und entsprechen
damit genau dem Stand dieses Releases (Alpine $ALPINE), nicht einem
spaeteren Mirror-Stand.

### Spaeter ein Paket nachinstallieren

Auf diesem System haengen zwei Dinge zusammen, die man leicht verwechselt:

- \`/etc/apk/world\` sagt, **was** installiert sein soll
- der Boot installiert es aus dem **lokalen Repo auf p1** - nicht vom Mirror

Ein \`apk add\` auf dem laufenden System landet nur im tmpfs. Ist das Paket
nicht unter \`/media/LABEL=ALPINE/apks/aarch64/\`, fehlt es nach dem
naechsten Neustart - obwohl es in \`world\` steht und \`lbu status\` sauber
meldet. \`lbu\` sichert Konfiguration, keine Pakete.

Ein neues Paket dauerhaft installieren:

\`\`\`sh
# Cache auf die Karte legen, damit die .apk dort landet
mkdir -p /media/LABEL=ALPINE/cache
ln -sf /media/LABEL=ALPINE/cache /etc/apk/cache

apk add <paket>

# in das Repo uebernehmen, das der Boot liest. Der Cache-Name traegt einen
# Hash-Suffix (name-ver-rel.abcdef12.apk), der Repo-Name nicht.
cd /media/LABEL=ALPINE/cache
for f in *.apk; do
    clean=\$(echo "\$f" | sed -E 's/\.[0-9a-f]{8}\.apk$/.apk/')
    [ -e "/media/LABEL=ALPINE/apks/aarch64/\$clean" ] || cp "\$f" "/media/LABEL=ALPINE/apks/aarch64/\$clean"
done
sync
\`\`\`

Danach **neu booten und pruefen**, ob das Paket noch da ist. Ein sauberes
\`lbu status\` ist dabei kein Beweis - das war bei Tailscale und Docker der
Fall, und beide fehlten nach dem Reboot.


## 6. Container-Stack

Das Release enthaelt den Code nicht als Verzeichnis - Dockerfiles und
Compose-Datei liegen im Git-Repo. \`git\` ist hier **nicht** installiert (es
steht nicht in \`/etc/apk/world\`), deshalb den Tarball ziehen:

\`\`\`sh
mkdir -p /opt && cd /opt
wget -q https://github.com/swiss-pi/swiss-pi/archive/refs/heads/development.tar.gz -O repo.tgz
tar -xzf repo.tgz
cd swiss-pi-development/features
\`\`\`

Verzeichnisse und Konfiguration anlegen. **Ohne die Config-Dateien startet der
Scanner mit seinem eingebauten Platzhalter (\`target: 127.0.0.1\`) und liefert
keine brauchbaren Ergebnisse** - das Netzwerk muss unten eingetragen werden:

\`\`\`sh
mkdir -p /mnt/docker/nmap-config \
         /mnt/docker/nmap-data/output \
         /mnt/docker/nmap-data/logs \
         /mnt/docker/nmap-data/work
cp nmap-container/nmap.json nmap-container/nmap.lastknowngood.json /mnt/docker/nmap-config/

# Zielnetz eintragen (Beispiel: das lokale /24), dann Scanner neu starten
sed -i 's|"target":.*\[.*\]|"target": ["192.168.1.0/24"]|' /mnt/docker/nmap-config/nmap.json
grep -A1 '"target"' /mnt/docker/nmap-config/nmap.json
\`\`\`

**Auch das Intervall anpassen.** Die mitgelieferte Beispiel-Konfiguration
scannt jede Sekunde (\`"interval_seconds": 1\`), was den Pi dauerhaft
beschaeftigt. Ein sinnvoller Wert ist 3600 (stuendlich):

\`\`\`sh
sed -i 's|"interval_seconds": *[0-9]*|"interval_seconds": 3600|' /mnt/docker/nmap-config/nmap.json
\`\`\`

Hinweis: das Ziel muss vor dem ersten Scan stimmen. Im Betrieb laesst es sich
jederzeit aendern - der Scanner pollt die Datei alle 5 Sekunden.

Stack bauen und starten (nmap wird aus Quellen kompiliert, auf einem Pi 5
dauert das etwa 10-15 Minuten):

\`\`\`sh
docker compose up -d --build
docker compose ps
\`\`\`

Dashboard: \`http://<adresse>:8080/\` - \`/\`, \`/nmap\` und \`/api/scans/\`
sollten alle HTTP 200 liefern.

Startet der Stack nach einem Neustart nicht von selbst: Container, die per
\`docker stop\` angehalten wurden, kommen wegen \`restart: unless-stopped\`
bewusst nicht zurueck. Dann \`docker compose up -d\` ausfuehren.

## 7. Persistente Logs

\`/var/log\` liegt im tmpfs-Overlay und waere nach jedem Neustart oder
Stromausfall leer - ein Absturz laesst sich dann nicht mehr nachvollziehen.
Das Release legt es deshalb auf die zweite Partition:

\`\`\`sh
/usr/local/bin/var-log-persist.sh
mountpoint /var/log        # muss "/var/log is a mountpoint" melden
\`\`\`

Das Skript wird beim Boot aus \`start_pre()\` von \`/etc/init.d/bootmisc\`
aufgerufen, also frueh genug, dass auch \`/var/log/dmesg\` auf der Karte landet.
Es ist bereits konfiguriert - ein manueller Aufruf ist nur zur Kontrolle noetig.

Logs liegen unter \`/mnt/docker/var-log/\`. Sie ueberleben Neustarts, sind aber
nicht rotiert; bei Bedarf \`messages\` von Zeit zu Zeit kuerzen.

## Bezugsgroessen dieses Releases

| Datei | Bytes | SHA256 |
|---|---|---|
| swiss-pi-boot-$VERSION.tar.gz | $BOOT_SIZE | \`$BOOT_SHA\` |
| swiss-pi-config-$VERSION.tar.gz | $CONF_SIZE | \`$CONF_SHA\` |

Alpine \`$ALPINE\`, Kernel \`$KERNEL\`, gebaut $BUILT.
EOF

# ---------------------------------------------------------------------- Ausgabe
log "fertig: $OUT"
ls -l "$OUT"
echo
echo "Nach dem Pruefen hochladen (vom Laptop, mit gh):"
echo "  gh release create v$VERSION $OUT/*.tar.gz $OUT/manifest.json $OUT/restore.md \\"
echo "      --repo swiss-pi/swiss-pi --title \"Swiss-Pi OS v$VERSION\" --notes-file $OUT/restore.md"
