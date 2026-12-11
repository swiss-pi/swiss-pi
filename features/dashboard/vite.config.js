import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5000,
    // Im Deployment liefert nginx die Scan-Events unter /api/scans/ aus.
    // Im Dev-Server gibt es diese Route nicht, daher hier auf das laufende
    // Dashboard auf dem Pi umleiten - so verhält sich dev wie production.
    // Nur für die lokale Entwicklung relevant, nicht für den Container.
    proxy: {
      '/api': {
        target: 'http://192.168.1.225:8080',
        changeOrigin: true,
      },
    },
  },
})
