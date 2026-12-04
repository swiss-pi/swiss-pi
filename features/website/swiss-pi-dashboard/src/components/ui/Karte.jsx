import { Link } from 'react-router-dom'
import './Karte.css'

function Karte({ titel, fachname, untertitel, icon, link, linkText, children }) {
    return (
        <section className="karte">
            <div className="karte-kopf">
                <div className="karte-titel">
                    {icon && <img src={icon} alt="" className="karte-icon" />}
                    <div>
                        <h2>{link ? <Link to={link} className="karte-titel-link">{titel}</Link> : titel}</h2>
                        {fachname && <p className="karte-fach">{fachname}</p>}
                        {untertitel && <p className="karte-unter">{untertitel}</p>}
                    </div>
                </div>
                {link && linkText && <Link to={link} className="karte-link">{linkText}</Link>}
            </div>

            {children}
        </section>
    )
}

export default Karte
