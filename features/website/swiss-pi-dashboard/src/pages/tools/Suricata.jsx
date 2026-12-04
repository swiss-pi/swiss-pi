import ToolSeite from '../../components/ui/ToolSeite.jsx'

function Suricata() {
    return (
        <ToolSeite
            titel="Angriffswächter"
            fachname="Suricata · Angriffserkennung (IDS)"
            beschreibung="Prüft den ganzen Datenverkehr im Netzwerk und schlägt Alarm, wenn etwas nach einem Angriff aussieht."
            kacheln={[
                { name: 'Warnungen heute', wert: '–' },
                { name: 'Kritisch', wert: '–' },
                { name: 'Hoch', wert: '–' },
                { name: 'Wächter aktiv?', wert: '–' },
            ]}
        />
    )
}

export default Suricata
