// Daten aus den nmap-Events des Scanners statt aus Mock-Daten.
//
// Der Scanner (Container nmap-scanner) schreibt pro Host ein JSON-Event nach
// /mnt/docker/nmap-data/output. Das Dashboard-nginx liefert dieses Verzeichnis
// unter /api/scans/ als JSON-Listing aus (autoindex_format json).
//
// Ablauf: Listing holen -> neuesten Scan-Zeitstempel bestimmen -> nur die Events
// dieses Scans laden. Jeder Scan findet mehrere Hosts, also mehrere Events.

// Risikostufe hängt am Port, nicht an der Service-Version: -sV liefert manchmal
// keine Version (z. B. bei manchen Router-Diensten), dann darf die Einstufung
// nicht stillschweigend verschwinden.
//
// "gefahr"  – Praktisch immer ausnutzbar, wird von Schadsoftware automatisch
//             angegriffen: Telnet (23, Klartext-Login), SMB (445, WannaCry &
//             Co.), RDP (3389, Sitzungsentführung / Brute-Force).
// "warnung" – Nach außen offen, aber erst mit Fehlkonfiguration gefährlich:
//             FTP (21, Klartext, oft anonymous), NFS (2049), Docker-API (2375
//             unverschlüsselt, 2376 per TLS - beides gibt root auf dem Host, ein
//             exponierter Docker-API-Port ist deshalb immer eine Warnung),
//             MySQL/Mongo/Redis (kein Auth bzw. schwache Defaults), VNC (5900,
//             oft ohne Passwort).
const GEFAHR_PORTS = [23, 3389, 445]
const WARNUNG_PORTS = [21, 2049, 2375, 2376, 3306, 5900, 6379, 27017]

// Reihenfolge der Stufen - höchste gewinnt, damit ein Gerät mit FTP und Telnet
// als "gefahr" erscheint und nicht als "warnung".
const STUFEN = ['sicher', 'warnung', 'gefahr']

const TIMEOUT_MS = 5000
// Obergrenze, damit die Seite bei sehr vielen Events nicht ewig lädt.
const MAX_EVENTS = 300

// Ein Event -> eine Zeile, wie sie die UI erwartet:
// { host, name, ports, os, status, dienste, warnungen }
function zuErgebnis(event) {
    const p = event?.payload
    if (!p) return null

    const host = p.ipv4_address || p.ipv6_address
    if (!host) return null

    // Nur wirklich offene Ports zählen, gefilterte nicht.
    const offenePorts = (p.ports || []).filter(
        (x) => x.state === 'open' && typeof x.port === 'number'
    )
    const ports = offenePorts.map((x) => x.port)

    // Dienstname und Version getrennt, damit die UI nur die Version anhängt,
    // wenn -sV tatsächlich eine geliefert hat.
    const dienste = {}
    for (const x of offenePorts) {
        const dienst = x.service || {}
        dienste[x.port] = {
            name: dienst.name || null,
            produkt: dienst.product || null,
            version: [dienst.product, dienst.version].filter(Boolean).join(' ') || null,
        }
    }

    // Name: PTR-Hostname, sonst letztes Oktett - so ist die Zeile nie leer.
    const hostname = p.hostnames?.[0]?.name
    const name = hostname || 'Gerät ' + String(host).split('.').pop()

    // Betriebssystem: mit -O befüllt (os_detected = bester nmap-Treffer). Der
    // String ist oft vage, z. B. "Linux 3.2 - 4.14", und bei wenigen offenen
    // Ports auch mal komplett daneben (Firewall-Routern fehlt die Signatur).
    // Deshalb zeigt die UI den Wert unverändert, aber in eigener, umbrechender
    // Spalte.
    const os = p.os_detected || 'Unbekannt'

    // Stufe aus den offenen Ports; Bezeichnungen für die Warnungs-Box.
    const gefahr = ports.filter((port) => GEFAHR_PORTS.includes(port))
    const warnung = ports.filter((port) => WARNUNG_PORTS.includes(port))

    const stufe = gefahr.length > 0 ? 'gefahr' : warnung.length > 0 ? 'warnung' : 'sicher'

    const warnungen = [...gefahr.map((port) => ({ port, stufe: 'gefahr' })),
                       ...warnung.map((port) => ({ port, stufe: 'warnung' }))]
        .sort((a, b) => STUFEN.indexOf(b.stufe) - STUFEN.indexOf(a.stufe))

    return { host, name, ports, os, status: stufe, dienste, warnungen }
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
