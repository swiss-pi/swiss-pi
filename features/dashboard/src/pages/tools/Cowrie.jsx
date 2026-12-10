import ToolSeite from '../../components/ui/ToolSeite.jsx'

function Cowrie() {
    return (
        <ToolSeite
            titel="Köder-Falle"
            fachname="Cowrie · SSH-Honeypot"
            beschreibung="Ein absichtlich offener, falscher Zugang. Angreifer tappen hinein und wir sehen genau, was sie versuchen."
            kacheln={[
                { name: 'Einbruchsversuche heute', wert: '–' },
                { name: 'Verschiedene Angreifer', wert: '–' },
                { name: 'Versuchte Anmeldungen', wert: '–' },
                { name: 'Eingetippte Befehle', wert: '–' },
            ]}
        />
    )
}

export default Cowrie
