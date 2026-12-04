import './StatusPille.css'

// Wörter für die drei Status-Werte aus den Daten
const woerter = {
    sicher: 'Sicher',
    warnung: 'Warnung',
    gefahr: 'Gefahr',
}

// Kleine farbige Pille. "text" ist optional, sonst wird das passende Wort genommen.
function StatusPille({ status, text }) {
    return <span className={'status ' + status}>{text || woerter[status]}</span>
}

export default StatusPille
