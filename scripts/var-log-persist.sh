#!/bin/sh
# var-log-persist.sh - bind-mountet /var/log auf die zweite Partition.
#
# Ohne das liegt /var/log im tmpfs-Overlay: jeder Neustart und jeder
# Stromausfall loescht alle Meldungen. Genau das hat die Diagnose des
# letzten Absturzes unmoeglich gemacht.
#
# Ziel: /mnt/docker/var-log auf mmcblk0p2 (ext4, LABEL=DOCKER).
#
# Reihenfolge: wird aus start_pre() von /etc/init.d/bootmisc aufgerufen, weil
# bootmisc selbst /var/log/dmesg schreibt und im boot-Runlevel laeuft - also
# VOR docker und damit vor dem Mount des Docker-Datenverzeichnisses. p2 wird
# hier direkt per UUID gemountet, nicht ueber den Docker-Hook.

LABEL_UUID="4d449afb-a657-4c6d-b1af-48155073d679"
DOCKER_MNT="/mnt/docker"
LOGDIR="$DOCKER_MNT/var-log"

log() { echo "var-log-persist: $*"; }

# Nur einmal pro Boot. Ein zweiter Aufruf wuerde auf das schon gemountete
# Verzeichnis zurueckgreifen und das tmpfs mit sich selbst ueberdecken.
if mountpoint -q /var/log; then
    log "/var/log ist bereits ein eigener Mountpoint - nichts zu tun"
    exit 0
fi

# p2 finden. Sie kann schon von einem frueheren Hook gemountet sein.
DEV=""
for d in /dev/disk/by-uuid/$LABEL_UUID /dev/mmcblk0p2; do
    if [ -e "$d" ]; then DEV="$d"; break; fi
done

if [ -z "$DEV" ]; then
    log "WARNUNG: Partition $LABEL_UUID nicht gefunden - /var/log bleibt fluechtig"
    exit 0
fi

# Nach dem Auftauchen des Geraeteknotens warten: die SD-Karte wird manchmal
# spaeter erkannt als der Kernel-Start, dann ist das by-uuid-Link noch nicht da.
i=0
while [ ! -e "$DEV" ] && [ $i -lt 10 ]; do
    sleep 1
    i=$((i + 1))
done

if ! mountpoint -q "$DOCKER_MNT"; then
    mkdir -p "$DOCKER_MNT"
    if ! mount -o rw,noatime "$DEV" "$DOCKER_MNT"; then
        log "WARNUNG: Mount von $DEV auf $DOCKER_MNT fehlgeschlagen - /var/log bleibt fluechtig"
        exit 0
    fi
    log "p2 auf $DOCKER_MNT gemountet"
fi

mkdir -p "$LOGDIR"

# Rechte und Besitzer des tmpfs-/var/log auf das Zielverzeichnis uebertragen,
# sonst kann syslogd (wheel) bzw. chrony nicht schreiben.
chmod 755 "$LOGDIR"
chown root:root "$LOGDIR"

# Die Unterverzeichnisse, die Dienste erwarten und die eigene Besitzer haben.
mkdir -p "$LOGDIR/chrony"
chown chrony:chrony "$LOGDIR/chrony" 2>/dev/null || true
chmod 750 "$LOGDIR/chrony" 2>/dev/null || true

# Dateien, die schon im tmpfs liegen (z. B. dmesg vom Kernel-Start), einmalig
# mitnehmen - sie sind nach dem Mount sonst nicht mehr sichtbar.
for f in /var/log/*; do
    [ -f "$f" ] || continue
    b=$(basename "$f")
    [ -e "$LOGDIR/$b" ] || cp -p "$f" "$LOGDIR/$b" 2>/dev/null || true
done

# Ein Haengenbleiben am Verzeichnis, das gleich ueberdeckt wird, wuerde den
# Mount zum Scheitern bringen.
if ! mount --bind "$LOGDIR" /var/log; then
    log "WARNUNG: bind-Mount fehlgeschlagen - /var/log bleibt fluechtig"
    exit 0
fi

log "/var/log ist jetzt persistent unter $LOGDIR"
exit 0
