import Login from "./pages/login/Login.jsx";
import {Route, Routes} from "react-router-dom";
import Registrieren from "./pages/login/Registrieren.jsx";
import Hauptseite from "./pages/hauptseite/Hauptseite.jsx";
import Nmap from "./pages/tools/Nmap.jsx";
import Suricata from "./pages/tools/Suricata.jsx";
import Cowrie from "./pages/tools/Cowrie.jsx";
import Mitre from "./pages/tools/Mitre.jsx";
import Layout from "./components/layout/Layout.jsx";          // NEU

function App() {
  return (
      <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/registrieren" element={<Registrieren />} />

          {/* NEU: alle Seiten hier drinnen bekommen die Seitenleiste */}
          <Route element={<Layout />}>
              <Route path="/" element={<Hauptseite />} />
              <Route path="/nmap" element={<Nmap />} />
              <Route path="/suricata" element={<Suricata />} />
              <Route path="/cowrie" element={<Cowrie />} />
              <Route path="/mitre" element={<Mitre />} />
          </Route>
      </Routes>
  )
}

export default App
