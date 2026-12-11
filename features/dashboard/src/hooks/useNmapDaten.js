import { useEffect, useState } from 'react'
import { ladeNeuestenScan } from '../data/nmapDaten.js'
import { nmapErgebnisse as mockErgebnisse } from '../data/mockDaten.js'

// Lädt die echten Scan-Ergebnisse. Solange nichts geladen ist oder wenn der
// Abruf fehlschlägt, werden die Mock-Daten gezeigt - mit `istMock` als Hinweis,
// damit die Seite nicht vorgibt, echte Daten zu zeigen.
export default function useNmapDaten() {
    const [daten, setDaten] = useState(mockErgebnisse)
    const [istMock, setIstMock] = useState(true)
    const [laedt, setLaedt] = useState(true)

    useEffect(() => {
        let abgebrochen = false

        ladeNeuestenScan()
            .then((ergebnisse) => {
                if (abgebrochen) return
                if (ergebnisse && ergebnisse.length > 0) {
                    setDaten(ergebnisse)
                    setIstMock(false)
                }
            })
            .catch(() => {
                // Fehler bewusst verschluckt: Mock-Daten bleiben stehen.
            })
            .finally(() => {
                if (!abgebrochen) setLaedt(false)
            })

        return () => { abgebrochen = true }
    }, [])

    return { daten, istMock, laedt }
}
