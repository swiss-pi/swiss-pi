import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Barrierefreiheit, { optionen } from './Barrierefreiheit.jsx'
import './KopfMenue.css'

// gespeicherte Einstellungen aus dem Browser holen (oder leer, wenn noch nichts gespeichert ist)
function ladeEinstellungen() {
    try {
        return JSON.parse(localStorage.getItem('barrierefreiheit')) || {}
    } catch {
        return {}
    }
}

function KopfMenue() {
    const [menueOffen, setMenueOffen] = useState(false)
    const [fensterOffen, setFensterOffen] = useState(false)
    const [einstellungen, setEinstellungen] = useState(ladeEinstellungen)

    // jedes Mal, wenn sich ein Schalter ändert: Klassen auf <html> setzen und speichern
    useEffect(() => {
        optionen.forEach((o) => {
            document.documentElement.classList.toggle(o.id, einstellungen[o.id] === true)
        })
        localStorage.setItem('barrierefreiheit', JSON.stringify(einstellungen))
    }, [einstellungen])

    function umschalten(id) {
        setEinstellungen({ ...einstellungen, [id]: !einstellungen[id] })
    }

    function barrierefreiheitOeffnen() {
        setMenueOffen(false)
        setFensterOffen(true)
    }

    return (
        <div className="kopf-menue">
            <button
                className={menueOffen ? 'menue-knopf aktiv' : 'menue-knopf'}
                title="Menü"
                onClick={() => setMenueOffen(!menueOffen)}
            >
                <svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16" /></svg>
            </button>

            {menueOffen && (
                <ul className="menue-popup">
                    <li><Link to="/settings">Einstellungen</Link></li>
                    <li><button onClick={barrierefreiheitOeffnen}>Barrierefreiheit</button></li>
                    <li><Link to="/about">Über SwissPi</Link></li>
                    <li><Link to="/datenschutz">Datenschutz</Link></li>
                    <li><Link to="/login">Abmelden</Link></li>
                </ul>
            )}

            {fensterOffen && (
                <Barrierefreiheit
                    einstellungen={einstellungen}
                    umschalten={umschalten}
                    zuruecksetzen={() => setEinstellungen({})}
                    schliessen={() => setFensterOffen(false)}
                />
            )}
        </div>
    )
}

export default KopfMenue
