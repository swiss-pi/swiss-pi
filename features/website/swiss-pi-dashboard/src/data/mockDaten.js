// MOCK-DATEN: Fake-Daten, bis das Backend von Hörhan fertig ist.
// Die Schlüssel (critical, high, ...) bleiben englisch, weil das Backend sie so schickt.
// Was der Benutzer liest, steht in einfacher Sprache.

export const schweregrade = {
    critical: 3,
    high: 12,
    medium: 27,
    low: 54,
}

// Nmap: alle gefundenen Geräte. Das erste Gerät ist der Router (Mitte der Netzwerk-Karte).
// status: 'sicher' | 'warnung' | 'gefahr'
export const nmapErgebnisse = [
    { host: '192.168.1.1', name: 'Router', ports: [22, 80, 443], os: 'Linux', status: 'sicher' },
    { host: '192.168.1.23', name: 'Büro-PC', ports: [3389], os: 'Windows', status: 'warnung' },
    { host: '192.168.1.40', name: 'Unbekanntes Gerät', ports: [21, 23], os: 'Unbekannt', status: 'gefahr' },
    { host: '192.168.1.51', name: 'Handy', ports: [], os: 'iOS', status: 'sicher' },
    { host: '192.168.1.60', name: 'Drucker', ports: [80, 631], os: 'Linux', status: 'sicher' },
]

// Nmap: was die Port-Nummern bedeuten, in einfacher Sprache
export const portNamen = {
    21: 'Dateiübertragung (FTP, unverschlüsselt)',
    22: 'Fernzugang (SSH)',
    23: 'Fernzugang (Telnet, unverschlüsselt)',
    80: 'Webseite (HTTP)',
    443: 'Webseite (HTTPS)',
    631: 'Drucker-Dienst',
    3389: 'Windows-Fernsteuerung (RDP)',
}

// Nmap: frühere Scans (neuester zuerst)
export const scanVerlauf = [
    { id: 3, zeit: 'Heute, 09:41', art: 'Geräte suchen', geraete: 5, status: 'sicher', hinweis: 'Alles in Ordnung' },
    { id: 2, zeit: 'Gestern, 20:00', art: 'Komplett-Scan', geraete: 5, status: 'warnung', hinweis: '2 Warnungen' },
    { id: 1, zeit: '02.12., 02:15', art: 'Offene Ports prüfen', geraete: 4, status: 'sicher', hinweis: 'Alles in Ordnung' },
]

export const suricataAlerts = [
    { id: 1, zeit: '10:05:12', signatur: 'Jemand durchsucht das Netzwerk', schweregrad: 'medium', quelle: '192.168.1.99' },
    { id: 2, zeit: '10:07:45', signatur: 'Angriff auf Windows-Dateifreigabe', schweregrad: 'critical', quelle: '10.0.0.5' },
    { id: 3, zeit: '10:09:01', signatur: 'Passwort unverschlüsselt gesendet', schweregrad: 'low', quelle: '192.168.1.23' },
]

export const alarmeProStunde = [
    { stunde: '05', anzahl: 4 },
    { stunde: '06', anzahl: 6 },
    { stunde: '07', anzahl: 2 },
    { stunde: '08', anzahl: 8 },
    { stunde: '09', anzahl: 5 },
    { stunde: '10', anzahl: 11 },
]

export const cowrieSessions = [
    { id: 'a1', zeit: '09:58', ip: '45.12.33.8', benutzer: 'root', passwort: '123456', befehle: ['uname -a'] },
    { id: 'a2', zeit: '10:03', ip: '91.200.4.17', benutzer: 'admin', passwort: 'admin', befehle: ['cat /etc/passwd'] },
]

export const mitreTechniken = [
    { id: 'T1046', name: 'Netzwerk ausspähen', anzahl: 8 },
    { id: 'T1110', name: 'Passwörter durchprobieren', anzahl: 15 },
    { id: 'T1059', name: 'Befehle einschleusen', anzahl: 4 },
]
