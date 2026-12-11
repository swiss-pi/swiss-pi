import { useState } from 'react'
import Karte from '../../components/ui/Karte.jsx'
import StatusPille from '../../components/ui/StatusPille.jsx'
import Tabelle from '../../components/ui/Tabelle.jsx'
import Button from '../../components/ui/Button.jsx'
import ScanFenster, { scanArten } from './ScanFenster.jsx'
import { scanVerlauf } from '../../data/mockDaten.js'
import useNmapDaten from '../../hooks/useNmapDaten.js'
import './Nmap.css'

// Port-Beschreibung: erst die bekannten Namen, sonst der nmap-Dienstname als
// Rückfall. Wichtig, weil -F nur die 100 häufigsten Ports scannt und dort auch
// einzelne Ports auftauchen, die in den Mock-Daten fehlen.
const PORT_NAMEN = {
    21: 'Dateiübertragung (FTP, unverschlüsselt)',
    22: 'Fernzugang (SSH)',
    23: 'Fernzugang (Telnet, unverschlüsselt)',
    53: 'Namensauflösung (DNS)',
    80: 'Webseite (HTTP)',
    443: 'Webseite (HTTPS)',
    445: 'Windows-Dateifreigabe (SMB)',
    631: 'Drucker-Dienst',
    2049: 'Netzwerk-Dateisystem (NFS)',
    2375: 'Docker-Steuerung (unverschlüsselt)',
    2376: 'Docker-Steuerung (HTTPS)',
    3306: 'Datenbank (MySQL)',
    3389: 'Windows-Fernsteuerung (RDP)',
    5900: 'Bildschirm-Fernsteuerung (VNC)',
    6379: 'Datenbank (Redis)',
    27017: 'Datenbank (MongoDB)',
}

function portName(port, dienste) {
    return PORT_NAMEN[port] || dienste?.[port]?.name || 'Port ' + port
}

function Nmap() {
    // ist das Einstellungs-Fenster offen, läuft gerade ein Scan, und die Liste der Scans
    const [fensterOffen, setFensterOffen] = useState(false)
    const [laeuft, setLaeuft] = useState(false)
    const [verlauf, setVerlauf] = useState(scanVerlauf)

    // Echte Scan-Ergebnisse aus den nmap-Events; fällt auf Mock-Daten zurück.
    const { daten: nmapErgebnisse, istMock } = useNmapDaten()

    // Geräte, bei denen etwas nicht passt
    const probleme = nmapErgebnisse.filter((g) => g.status !== 'sicher')

    // Wird vom Fenster aufgerufen, mit den gewählten Einstellungen { art }.
    // Fake-Scan: 2 Sekunden "läuft", dann kommt eine neue Zeile oben in den Verlauf.
    // Später schickt das hier die Einstellungen an Hörhans Backend.
    function scanStarten(einstellungen) {
        setFensterOffen(false)
        const art = scanArten.find((a) => a.id === einstellungen.art)

        setLaeuft(true)
        setTimeout(() => {
            const neu = {
                id: Date.now(),
                zeit: 'Gerade eben',
                art: art.name,
                geraete: nmapErgebnisse.length,
                status: probleme.length > 0 ? 'warnung' : 'sicher',
                hinweis: probleme.length > 0 ? probleme.length + ' Warnungen' : 'Alles in Ordnung',
            }
            setVerlauf([neu, ...verlauf])
            setLaeuft(false)
        }, 2000)
    }

    return (
        <div className="nmap-seite">
            {/* Überschrift links, Scan-Knopf rechts */}
            <header className="nmap-kopf">
                <h1>Geräte im Netzwerk</h1>
                <Button klasse="scan-knopf" onClick={() => setFensterOffen(true)} disabled={laeuft}>
                    {laeuft ? 'Scan läuft …' : 'Scan starten'}
                </Button>
            </header>

            {/* Hinweis, wenn keine echten Scandaten verfügbar sind */}
            {istMock && (
                <p className="mock-hinweis">
                    Beispieldaten – noch keine Ergebnisse vom Scanner geladen.
                </p>
            )}

            {/* ---------- Ergebnisse ---------- */}
            <Karte titel="Letzte Ergebnisse">
                {probleme.length === 0 && (
                    <div className="ergebnis sicher">
                        <strong>Alles in Ordnung</strong>
                        <p>Alle Geräte sind bekannt und haben keine unsicheren Zugänge.</p>
                    </div>
                )}
                {/* Ein Kasten pro Warnung, nicht pro Gerät: ein Gerät mit Telnet
                    und FTP soll beide Gründe zeigen, nicht nur "2 Zugänge". */}
                {probleme.map((g) =>
                    g.warnungen && g.warnungen.length > 0 ? (
                        g.warnungen.map((w) => (
                            <div key={g.host + '-' + w.port} className={'ergebnis ' + w.stufe}>
                                <strong>
                                    {g.name}: {portName(w.port, g.dienste)}
                                </strong>
                                <p>
                                    {w.stufe === 'gefahr'
                                        ? 'Sofort prüfen – dieser Dienst ist praktisch immer ausnutzbar.'
                                        : 'Prüfen, ob dieser Dienst wirklich von außen erreichbar sein muss.'}
                                    {g.dienste?.[w.port]?.version && ' · ' + g.dienste[w.port].version}
                                </p>
                            </div>
                        ))
                    ) : (
                        <div key={g.host} className={'ergebnis ' + g.status}>
                            <strong>
                                {g.name}: {g.ports.length} offene Zugänge
                            </strong>
                            <p>{g.ports.map((p) => portName(p, g.dienste)).join(', ')}</p>
                        </div>
                    )
                )}
            </Karte>

            {/* ---------- Alle Geräte ---------- */}
            <Karte titel="Alle Geräte">
                <Tabelle
                    spalten={[
                        { titel: 'Gerät' },
                        { titel: 'IP-Adresse', klasse: 'nur-pc' },
                        { titel: 'Offene Zugänge (Ports)' },
                        { titel: 'Betriebssystem', klasse: 'nur-pc' },
                        { titel: 'Status', klasse: 'rechts' },
                    ]}
                >
                    {nmapErgebnisse.map((g) => (
                        <tr key={g.host}>
                            <td>{g.name}</td>
                            <td className="mono nur-pc">{g.host}</td>
                            <td>
                                {g.ports.length === 0 && <span className="grau">keine</span>}
                                {g.ports.map((p) => (
                                    <span key={p} className="port-block">
                                        <span
                                            className={'port-pille' + ((g.warnungen || []).some((w) => w.port === p) ? ' risikoport ' + g.warnungen.find((w) => w.port === p).stufe : '')}
                                            title={portName(p, g.dienste)}
                                        >{p}</span>
                                        {/* Version nur zeigen, wenn -sV wirklich eine gefunden hat */}
                                        {g.dienste?.[p]?.version && (
                                            <span className="dienst-version">{g.dienste[p].version}</span>
                                        )}
                                    </span>
                                ))}
                            </td>
                            <td className="nur-pc os-spalte">{g.os}</td>
                            <td className="rechts">
                                <StatusPille status={g.status} />
                            </td>
                        </tr>
                    ))}
                </Tabelle>
            </Karte>

            {/* ---------- Scan-Verlauf ---------- */}
            <Karte titel="Scan-Verlauf">
                <Tabelle
                    spalten={[
                        { titel: 'Wann' },
                        { titel: 'Art des Scans' },
                        { titel: 'Geräte gefunden', klasse: 'nur-pc' },
                        { titel: 'Ergebnis', klasse: 'rechts' },
                    ]}
                >
                    {verlauf.map((s) => (
                        <tr key={s.id}>
                            <td className="mono">{s.zeit}</td>
                            <td>{s.art}</td>
                            <td className="nur-pc">{s.geraete}</td>
                            <td className="rechts">
                                <StatusPille status={s.status} text={s.hinweis} />
                            </td>
                        </tr>
                    ))}
                </Tabelle>
            </Karte>

            {/* Einstellungs-Fenster, nur wenn offen */}
            {fensterOffen && (
                <ScanFenster
                    schliessen={() => setFensterOffen(false)}
                    starten={scanStarten}
                />
            )}
        </div>
    )
}

export default Nmap
