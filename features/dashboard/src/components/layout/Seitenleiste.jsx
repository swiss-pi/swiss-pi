import { useEffect, useState } from 'react'
import { NavLink } from 'react-router-dom'
import './Seitenleiste.css'

// Icons liegen in src/assets/icons. Vite macht aus dem Import eine URL zur Datei.
import uebersichtIcon from '../../assets/icons/uebersicht.svg'
import nmapIcon from '../../assets/icons/nmap.svg'
import suricataIcon from '../../assets/icons/suricata.svg'
import cowrieIcon from '../../assets/icons/cowrie.svg'
import mitreIcon from '../../assets/icons/mitre.svg'

const seiten = [
    { ziel: '/', titel: 'Übersicht', icon: uebersichtIcon },
    { ziel: '/nmap', titel: 'Geräte im Netzwerk (Nmap)', icon: nmapIcon },
    { ziel: '/suricata', titel: 'Angriffswächter (Suricata)', icon: suricataIcon },
    { ziel: '/cowrie', titel: 'Köder-Falle (Cowrie)', icon: cowrieIcon },
    { ziel: '/mitre', titel: 'Angriffsmethoden (MITRE ATT&CK)', icon: mitreIcon },
]

function Seitenleiste() {
    // hell = true → weißer Hintergrund. Startwert aus dem Browser-Speicher.
    // Wenn noch nichts gespeichert ist, startet die Seite hell.
    const [hell, setHell] = useState(() => localStorage.getItem('farbmodus') !== 'dunkel')

    // bei jeder Änderung: Klasse "hell" auf <html> setzen und merken
    useEffect(() => {
        document.documentElement.classList.toggle('hell', hell)
        localStorage.setItem('farbmodus', hell ? 'hell' : 'dunkel')
    }, [hell])

    return (
        <nav className="seitenleiste">
            <img src="/swisspi-icon.png" alt="SwissPi" className="seitenleiste-logo" />

            {seiten.map((s) => (
                <NavLink
                    key={s.ziel}
                    to={s.ziel}
                    end
                    title={s.titel}
                    className={({ isActive }) => (isActive ? 'icon-link aktiv' : 'icon-link')}
                >
                    {/* Das SVG wird als "Maske" benutzt: so bekommt es die Textfarbe (grau, weiß wenn aktiv, schwarz im hellen Modus) */}
                    <span className="icon-bild" style={{ maskImage: `url("${s.icon}")`, WebkitMaskImage: `url("${s.icon}")` }}></span>
                </NavLink>
            ))}

            {/* Platzhalter schiebt den Hell/Dunkel-Knopf ganz nach unten */}
            <div className="seitenleiste-platz"></div>

            <button
                className="icon-link"
                title={hell ? 'Dunkler Modus' : 'Heller Modus'}
                onClick={() => setHell(!hell)}
            >
                {hell ? (
                    // Mond: zurück zu dunkel
                    <svg viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" /></svg>
                ) : (
                    // Sonne: zu hell wechseln
                    <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>
                )}
            </button>
        </nav>
    )
}

export default Seitenleiste
