import { useEffect } from 'react'
import './Barrierefreiheit.css'

// Die Schalter. "id" ist gleichzeitig die CSS-Klasse, die auf <html> gesetzt wird (siehe index.css).
export const optionen = [
    {
        id: 'farbenblind',
        titel: 'Farbenblindheit',
        text: 'Ersetzt Grün durch Blau und erhöht den Kontrast, damit sich die Schweregrade bei Rot-Grün-Schwäche unterscheiden lassen.',
        icon: <><circle cx="12" cy="12" r="9" /><path d="M12 3v18" /><path d="M12 3a9 9 0 0 1 0 18z" className="gefuellt" /></>,
    },
    {
        id: 'legasthenie',
        titel: 'Legasthenie',
        text: 'Größerer Abstand zwischen Buchstaben, Wörtern und Zeilen und eine einfachere Schrift.',
        icon: <><path d="M3 18l5-12 5 12M5 14h6" /><path d="M15 18v-5a3 3 0 0 1 6 0v5M15 15h6" /></>,
    },
    {
        id: 'grosse-schrift',
        titel: 'Größere Schrift',
        text: 'Vergrößert die ganze Seite, damit Texte und Zahlen leichter lesbar sind.',
        icon: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-5-5M11 8v6M8 11h6" /></>,
    },
    {
        id: 'hoher-kontrast',
        titel: 'Hoher Kontrast',
        text: 'Hellere graue Texte und deutlichere Ränder um alle Karten.',
        icon: <><circle cx="12" cy="12" r="9" /><path d="M12 3a9 9 0 0 0 0 18z" className="gefuellt" /></>,
    },
]

function Barrierefreiheit({ einstellungen, umschalten, zuruecksetzen, schliessen }) {
    // mit der Escape-Taste schließen
    useEffect(() => {
        function taste(e) {
            if (e.key === 'Escape') schliessen()
        }
        window.addEventListener('keydown', taste)
        return () => window.removeEventListener('keydown', taste)
    }, [schliessen])

    return (
        <div className="bf-hintergrund" onClick={schliessen}>
            {/* stopPropagation: Klick im Fenster soll es nicht schließen */}
            <div className="bf-fenster" role="dialog" aria-label="Barrierefreiheit" onClick={(e) => e.stopPropagation()}>
                <div className="bf-kopf">
                    <h2>Barrierefreiheit</h2>
                    <button className="bf-schliessen" onClick={schliessen} title="Schließen">✕</button>
                </div>

                <button className="bf-zuruecksetzen" onClick={zuruecksetzen}>
                    ↺ Alle Änderungen zurücksetzen
                </button>

                {optionen.map((o) => (
                    <div key={o.id} className="bf-option">
                        <div className="bf-option-kopf">
                            <svg viewBox="0 0 24 24" className="bf-icon">{o.icon}</svg>
                            <h3>{o.titel}</h3>
                            <button
                                role="switch"
                                aria-checked={einstellungen[o.id] === true}
                                aria-label={o.titel}
                                className={einstellungen[o.id] ? 'schalter an' : 'schalter'}
                                onClick={() => umschalten(o.id)}
                            >
                                <span></span>
                            </button>
                        </div>
                        <p>{o.text}</p>
                    </div>
                ))}
            </div>
        </div>
    )
}

export default Barrierefreiheit
