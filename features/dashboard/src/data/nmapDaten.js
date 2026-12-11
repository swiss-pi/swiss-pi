// Daten aus den nmap-Events des Scanners statt aus Mock-Daten.
//
// Der Scanner (Container nmap-scanner) schreibt pro Host ein JSON-Event nach
// /mnt/docker/nmap-data/output. Das Dashboard-nginx liefert dieses Verzeichnis
// unter /api/scans/ als JSON-Listing aus (autoindex_format json).
//
// Ablauf: Listing holen -> neuesten Scan-Zeitstempel bestimmen -> nur die Events
// dieses Scans laden. Jeder Scan findet mehrere Hosts, also mehrere Events.

// Ports, die als Warnung gelten: FTP, Telnet (beide unverschlüsselt),
// RDP (Windows-Fernsteuerung) und SMB (Dateifreigabe).
const RISIKO_PORTS = [21, 23, 3389, 445]

const TIMEOUT_MS = 5000
// Obergrenze, damit die Seite bei sehr vielen Events nicht ewig lädt.
const MAX_EVENTS = 300

// Ein Event -> eine Zeile, wie sie die UI erwartet:
// { host, name, ports, os, status }
function zuErgebnis(event) {
    const p = event?.payload
    if (!p) return null

    const host = p.ipv4_address || p.ipv6_address
    if (!host) return null

    // Nur wirklich offene Ports zählen, gefilterte nicht.
    const ports = (p.ports || [])
        .filter((x) => x.state === 'open')
        .map((x) => x.port)
        .filter((x) => typeof x === 'number')

    // Name: PTR-Hostname, sonst letztes Oktett - so ist die Zeile nie leer.
    const hostname = p.hostnames?.[0]?.name
    const name = hostname || 'Gerät ' + String(host).split('.').pop()

    // Betriebssystem ist mit -F immer null, weil keine OS-Erkennung läuft.
    const os = p.os_detected || 'Unbekannt'

    const status = ports.some((port) => RISIKO_PORTS.includes(port)) ? 'warnung' : 'sicher'

    return { host, name, ports, os, status }
}

async function mitTimeout(url) {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
    try {
        const antwort = await fetch(url, { signal: controller.signal, cache: 'no-store' })
        if (!antwort.ok) throw new Error('HTTP ' + antwort.status)
        return await antwort.json()
    } finally {
        clearTimeout(timer)
    }
}

// Neuesten Scan laden. Gibt null zurück, wenn etwas schiefgeht - der Aufrufer
// entscheidet dann, auf Mock-Daten zurückzufallen.
export async function ladeNeuestenScan() {
    // 1) Listing: [{ name, type, mtime, size }, ...]
    const listing = await mitTimeout('/api/scans/')
    if (!Array.isArray(listing)) return null

    const dateien = listing
        .filter((e) => e && e.type === 'file' && String(e.name).endsWith('.json'))
        .slice(-MAX_EVENTS)

    if (dateien.length === 0) return null

    // 2) Alle Events laden
    const geladen = await Promise.all(
        dateien.map(async (e) => {
            try {
                return await mitTimeout('/api/scans/' + encodeURIComponent(e.name))
            } catch {
                return null
            }
        })
    )

    const events = geladen.filter((e) => e && e.payload)
    if (events.length === 0) return null

    // 3) Neuesten Scan bestimmen. Wichtig: die Events eines Scans haben NICHT
    //    denselben Zeitstempel - jedes Host-Event wird geschrieben, sobald der
    //    jeweilige Host fertig gescannt ist (Sekunden auseinander). Deshalb
    //    werden Events nach Zeitnähe gruppiert, nicht nach exakter Gleichheit:
    //    alles innerhalb von SCAN_FENSTER_SEKUNDEN gehört zum selben Scan.
    const SCAN_FENSTER_SEKUNDEN = 120

    const zeit = (ev) => Date.parse(ev?.metadata?.timestamp || 0) || 0
    const sortiert = [...events].sort((a, b) => zeit(b) - zeit(a))

    const neuesteZeit = zeit(sortiert[0])
    const aktuellerScan = sortiert.filter(
        (ev) => neuesteZeit - zeit(ev) <= SCAN_FENSTER_SEKUNDEN * 1000
    )

    // 4) Pro Host nur einen Eintrag behalten (der neueste gewinnt)
    const proHost = new Map()
    for (const ev of aktuellerScan) {
        const ergebnis = zuErgebnis(ev)
        if (ergebnis) proHost.set(ergebnis.host, ergebnis)
    }

    const ergebnisse = [...proHost.values()]
    if (ergebnisse.length === 0) return null

    // 5) Sortierung nach IP, letztes Oktett numerisch
    ergebnisse.sort((a, b) => {
        const na = Number(String(a.host).split('.').pop())
        const nb = Number(String(b.host).split('.').pop())
        return (isNaN(na) || isNaN(nb)) ? String(a.host).localeCompare(String(b.host)) : na - nb
    })

    return ergebnisse
}
