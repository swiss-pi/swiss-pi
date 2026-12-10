import { useState } from 'react'
import { Link } from 'react-router-dom'
import './Menue.css'

function Menue({ position = 'links', mitLogout = false }) {
    const [offen, setOffen] = useState(false)

    return (
        <div className={'menue menue-' + position}>
            <button className="menue-button" onClick={() => setOffen(!offen)}>☰</button>

            {offen && (
                <ul className="menue-liste">
                    <li><Link to="/settings">Einstellungen</Link></li>
                    <li><Link to="/about">Über SwissPi</Link></li>
                    <li><Link to="/datenschutz">Datenschutz</Link></li>
                    {mitLogout && <li><Link to="/login">Abmelden</Link></li>}
                </ul>
            )}
        </div>
    )
}

export default Menue
