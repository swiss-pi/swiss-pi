import './Tabelle.css'

// Eine Tabelle für die ganze Seite.
// spalten: Liste der Überschriften, z. B. [{ titel: 'Gerät' }, { titel: 'Status', klasse: 'rechts' }]
//          klasse ist optional: 'rechts' = rechtsbündig, 'nur-pc' = am Handy ausblenden
// variante: 'linien' = Linien zwischen den Zeilen, 'zeilen' = jede Zeile ist ein graues Kästchen
// children: die Zeilen (<tr>…</tr>), die die Seite selbst baut
function Tabelle({ spalten, variante = 'linien', children }) {
    return (
        <table className={'tabelle tabelle-' + variante}>
            <thead>
                <tr>
                    {spalten.map((s) => (
                        <th key={s.titel} className={s.klasse}>{s.titel}</th>
                    ))}
                </tr>
            </thead>
            <tbody>{children}</tbody>
        </table>
    )
}

export default Tabelle
