import './Badge.css'

// Schlüssel vom Backend (englisch) → Wort, das der Benutzer sieht (deutsch)
const namen = {
    critical: 'Kritisch',
    high: 'Hoch',
    medium: 'Mittel',
    low: 'Niedrig',
}

function Badge({ schweregrad }) {
    return <span className={'badge badge-' + schweregrad}>{namen[schweregrad]}</span>
}

export default Badge
