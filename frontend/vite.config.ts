import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  // Proxy /api/* requests to the FastAPI backend during development.
  // This means the React app can call fetch('/api/plan') and Vite will
  // forward it to http://localhost:8000/plan — no CORS issues, no hardcoded
  // backend URLs in the frontend code.
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
