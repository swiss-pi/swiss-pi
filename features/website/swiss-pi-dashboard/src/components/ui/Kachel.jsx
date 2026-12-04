import './Kachel.css'

function Kachel({ name, anzahl, farbe, voll = false, badge }) {
    let klasse = 'kachel'
    if (voll) klasse += ' kachel-voll'
    if (anzahl === 0) klasse += ' kachel-leer'

    return (
        <div className={klasse} style={{ '--farbe': farbe }}>
            <div className="kachel-name">
                {farbe && !voll && <span className="kachel-farbe"></span>}
                {name}
            </div>
            <div className="kachel-anzahl">
                {anzahl}
                {badge && <span className="kachel-badge">{badge}</span>}
            </div>
        </div>
    )
}

export default Kachel
