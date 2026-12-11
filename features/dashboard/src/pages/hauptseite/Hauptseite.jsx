import Kachel from '../../components/ui/Kachel.jsx'
import Karte from '../../components/ui/Karte.jsx'
import Badge from '../../components/ui/Badge.jsx'
import StatusPille from '../../components/ui/StatusPille.jsx'
import Tabelle from '../../components/ui/Tabelle.jsx'
import {
    schweregrade,
    suricataAlerts,
    alarmeProStunde,
    cowrieSessions,
    mitreTechniken,
} from '../../data/mockDaten.js'
import useNmapDaten from '../../hooks/useNmapDaten.js'
import nmapLogo from '../../assets/logos/nmap.svg'
import suricataLogo from '../../assets/logos/suricata.svg'
import cowrieLogo from '../../assets/logos/cowrie.svg'
import mitreLogo from '../../assets/logos/mitre.svg'
import './Hauptseite.css'

function Hauptseite() {
    // Echte Scan-Ergebnisse aus den nmap-Events; fällt auf Mock-Daten zurück.
    const { daten: nmapErgebnisse, istMock } = useNmapDaten()

    // höchster Wert = 100 % Balkenhöhe bzw. -breite
    const maxProStunde = Math.max(...alarmeProStunde.map((a) => a.anzahl))
    const maxMitre = Math.max(...mitreTechniken.map((t) => t.anzahl))

    // MITRE: häufigste Technik zuerst
    const mitreSortiert = [...mitreTechniken].sort((a, b) => b.anzahl - a.anzahl)

    // Tabelle: neuester Alarm zuerst
    const letzteAlarme = [...suricataAlerts].reverse()

    return (
        <div className="hauptseite">
            <header className="kopf">
                <div>
                    <h1>Swiss<span className="logo-pi">Pi</span></h1>
                </div>
            </header>

            <div className="kachel-reihe">
                <Kachel
                    name="Kritisch"
                    anzahl={schweregrade.critical}
                    farbe="var(--critical)"
                    voll={schweregrade.critical > 0}
                    badge={schweregrade.critical > 0 ? 'sofort prüfen' : null}
                />
                <Kachel name="Hoch" anzahl={schweregrade.high} farbe="var(--high)" />
                <Kachel name="Mittel" anzahl={schweregrade.medium} farbe="var(--medium)" />
                <Kachel name="Niedrig" anzahl={schweregrade.low} farbe="var(--low)" />
            </div>

            <div className="karten-reihe">
                <Karte
                    titel="Geräte im Netzwerk"
                    icon={nmapLogo}
                    link="/nmap"
                >
                    <p className="gross">{nmapErgebnisse.length}<small>Geräte gefunden</small></p>
                    {istMock && (
                        <p className="mock-hinweis-klein">Beispieldaten</p>
                    )}
                    {/* gleiche Daten und Status wie auf der Nmap-Seite */}
                    {nmapErgebnisse.map((e) => (
                        <div key={e.host} className="listen-zeile">
                            <span className="geraet">
                                {e.name}
                                <code>{e.host}</code>
                            </span>
                            <StatusPille status={e.status} />
                        </div>
                    ))}
                </Karte>

                <Karte
                    titel="Angriffswächter"
                    icon={suricataLogo}
                    link="/suricata"
                >
                    <p className="gross">{suricataAlerts.length}<small>neue Warnungen</small></p>
                    <div className="saeulen">
                        {alarmeProStunde.map((a, i) => (
                            <div
                                key={a.stunde}
                                className={i === alarmeProStunde.length - 1 ? 'saeule aktuell' : 'saeule'}
                                style={{ height: (a.anzahl / maxProStunde) * 100 + '%' }}
                            ></div>
                        ))}
                    </div>
                    <div className="achse">
                        {alarmeProStunde.map((a) => <span key={a.stunde}>{a.stunde}</span>)}
                    </div>
                </Karte>

                <Karte
                    titel="Angriffsmethoden"
                    icon={mitreLogo}
                    link="/mitre"
                >
                    <div className="mitre-liste">
                        {mitreSortiert.map((t) => (
                            <div key={t.id} className="mitre-zeile">
                                <div className="mitre-text">
                                    <span><code>{t.id}</code>{t.name}</span>
                                    <span>{t.anzahl}×</span>
                                </div>
                                <div className="spur">
                                    <div style={{ width: (t.anzahl / maxMitre) * 100 + '%' }}></div>
                                </div>
                            </div>
                        ))}
                    </div>
                </Karte>
            </div>

            <div className="unten-reihe">
                <Karte
                    titel="Köder-Falle"
                    icon={cowrieLogo}
                    link="/cowrie"
                >
                    <p className="gross">{cowrieSessions.length}<small>Einbruchsversuche heute</small></p>
                    {cowrieSessions.map((s) => (
                        <div key={s.id} className="listen-zeile session">
                            <div className="session-oben">
                                <code>{s.ip}</code>
                                <span className="grau">{s.zeit}</span>
                            </div>
                            <code className="grau klein">
                                Login: {s.benutzer} / {s.passwort} · Befehl: {s.befehle[0]}
                            </code>
                        </div>
                    ))}
                </Karte>

                <Karte
                    titel="Letzte Warnungen"
                    link="/suricata"
                    linkText="Alle anzeigen →"
                >
                    <Tabelle
                        variante="zeilen"
                        spalten={[
                            { titel: 'Uhrzeit' },
                            { titel: 'Was ist passiert?' },
                            { titel: 'Von Gerät', klasse: 'nur-pc' },
                            { titel: 'Gefahr', klasse: 'rechts' },
                        ]}
                    >
                        {letzteAlarme.map((a) => (
                            <tr key={a.id}>
                                <td className="mono">{a.zeit}</td>
                                <td>{a.signatur}</td>
                                <td className="mono nur-pc">{a.quelle}</td>
                                <td className="rechts"><Badge schweregrad={a.schweregrad} /></td>
                            </tr>
                        ))}
                    </Tabelle>
                </Karte>
            </div>
        </div>
    )
}

export default Hauptseite
