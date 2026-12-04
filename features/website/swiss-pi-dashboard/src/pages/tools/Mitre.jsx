import ToolSeite from '../../components/ui/ToolSeite.jsx'

function Mitre() {
    return (
        <ToolSeite
            titel="Angriffsmethoden"
            fachname="MITRE ATT&CK"
            beschreibung="Ordnet jeden erkannten Angriff einer bekannten Methode aus einer weltweiten Angriffs-Liste zu."
            kacheln={[
                { name: 'Erkannte Methoden', wert: '–' },
                { name: 'Angriffsziele (Taktiken)', wert: '–' },
                { name: 'Zugeordnete Warnungen', wert: '–' },
                { name: 'Häufigste Methode', wert: '–' },
            ]}
        />
    )
}

export default Mitre
