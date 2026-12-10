import Kachel from './Kachel.jsx'
import './ToolSeite.css'

// Menue und "Zurück"-Link sind weg: das macht jetzt die Seitenleiste
function ToolSeite({ titel, fachname, beschreibung, kacheln, children }) {
    return (
        <div className="tool-seite">
            <div className="tool-kopf">
                <div>
                    <h1>{titel}</h1>
                    {fachname && <p className="tool-fach">{fachname}</p>}
                    {beschreibung && <p className="tool-beschreibung">{beschreibung}</p>}
                </div>
            </div>

            <div className="tool-kacheln">
                {kacheln.map((k) => (
                    <Kachel key={k.name} name={k.name} anzahl={k.wert} />
                ))}
            </div>

            {children}
        </div>
    )
}

export default ToolSeite
