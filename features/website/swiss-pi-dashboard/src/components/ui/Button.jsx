import './Button.css'

// Ein Knopf für die ganze Seite.
// variante: 'haupt' = rot gefüllt (wichtigste Aktion), 'rand' = nur mit Rahmen (z. B. Abbrechen)
// klasse: optional, eine zusätzliche CSS-Klasse von außen (z. B. für die Breite am Handy)
function Button({ variante = 'haupt', klasse, onClick, disabled = false, title, children }) {
    let className = 'knopf knopf-' + variante
    if (klasse) className += ' ' + klasse

    return (
        <button className={className} onClick={onClick} disabled={disabled} title={title}>
            {children}
        </button>
    )
}

export default Button
