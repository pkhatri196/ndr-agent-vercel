import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: proxy API calls to the FastAPI server (uvicorn on :8000)
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
