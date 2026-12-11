import { useState } from 'react'
import Karte from '../../components/ui/Karte.jsx'
import StatusPille from '../../components/ui/StatusPille.jsx'
import Tabelle from '../../components/ui/Tabelle.jsx'
import Button from '../../components/ui/Button.jsx'
import ScanFenster, { scanArten } from './ScanFenster.jsx'
import { portNamen, scanVerlauf } from '../../data/mockDaten.js'
import useNmapDaten from '../../hooks/useNmapDaten.js'
import './Nmap.css'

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
                {probleme.map((g) => (
                    <div key={g.host} className={'ergebnis ' + g.status}>
                        <strong>
                            {g.name}: {g.ports.length} {g.ports.length === 1 ? 'offener Zugang' : 'offene Zugänge'}
                        </strong>
                        <p>{g.ports.map((p) => portNamen[p] || 'Port ' + p).join(', ')}</p>
                    </div>
                ))}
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
                                    <span key={p} className="port-pille" title={portNamen[p]}>{p}</span>
                                ))}
                            </td>
                            <td className="nur-pc">{g.os}</td>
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
