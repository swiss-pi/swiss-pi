import { Outlet } from 'react-router-dom'
import Seitenleiste from './Seitenleiste.jsx'
import KopfMenue from './KopfMenue.jsx'
import './Layout.css'

function Layout() {
    return (
        <div className="layout">
            <Seitenleiste />
            <main className="layout-inhalt">
                <KopfMenue />
                <Outlet />
            </main>
        </div>
    )
}

export default Layout
