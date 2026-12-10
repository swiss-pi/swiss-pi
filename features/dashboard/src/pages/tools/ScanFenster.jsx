import { useEffect, useState } from 'react'
import Button from '../../components/ui/Button.jsx'
import './ScanFenster.css'

// Die Scan-Arten, die man auswählen kann. "befehl" wird nicht angezeigt, ist aber für das Backend gedacht.
export const scanArten = [
    { id: 'geraete', name: 'Geräte suchen', text: 'Findet alle Geräte, die gerade im Netzwerk sind.', befehl: 'nmap -sn' },
    { id: 'ports', name: 'Offene Ports prüfen', text: 'Zeigt, welche Zugänge bei den Geräten offen sind.', befehl: 'nmap -F' },
    { id: 'komplett', name: 'Komplett-Scan', text: 'Prüft zusätzlich Programme und Betriebssystem. Dauert länger.', befehl: 'nmap -sV -O' },
]

function ScanFenster({ schliessen, starten }) {
    // gewählte Scan-Art, Startwert: Geräte suchen
    const [art, setArt] = useState('geraete')

    // mit der Escape-Taste schließen (wie beim Barrierefreiheit-Fenster)
    useEffect(() => {
        function taste(e) {
            if (e.key === 'Escape') schliessen()
        }
        window.addEventListener('keydown', taste)
        return () => window.removeEventListener('keydown', taste)
    }, [schliessen])

    // die Einstellungen an die Nmap-Seite zurückgeben.
    // Das Netzwerk muss man nicht angeben: der Pi scannt automatisch das Netzwerk, in dem er steckt.
    function los() {
        starten({ art })
    }

    return (
        <div className="sf-hintergrund" onClick={schliessen}>
            {/* stopPropagation: Klick im Fenster soll es nicht schließen */}
            <div className="sf-fenster" role="dialog" aria-label="Scan einstellen" onClick={(e) => e.stopPropagation()}>
                <div className="sf-kopf">
                    <h2>Scan einstellen</h2>
                    <button className="sf-schliessen" onClick={schliessen} title="Schließen">✕</button>
                </div>

                <h3>Was soll geprüft werden?</h3>
                <div className="sf-arten">
                    {scanArten.map((a) => (
                        <button
                            key={a.id}
                            className={a.id === art ? 'sf-art aktiv' : 'sf-art'}
                            onClick={() => setArt(a.id)}
                        >
                            <strong>{a.name}</strong>
                            <span>{a.text}</span>
                        </button>
                    ))}
                </div>

                <div className="sf-knoepfe">
                    <Button variante="rand" onClick={schliessen}>Abbrechen</Button>
                    <Button onClick={los}>Scan starten</Button>
                </div>
            </div>
        </div>
    )
}

export default ScanFenster
