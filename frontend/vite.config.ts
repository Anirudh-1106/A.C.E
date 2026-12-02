import { readFileSync } from 'node:fs'
import type { ClientRequest } from 'node:http'
import { resolve } from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev only: proxy /api to the backend and attach the per-launch token, so it
// never reaches browser JavaScript. The backend writes it here on startup and
// it is re-read on every request, so backend restarts are picked up.
const TOKEN_FILE = resolve(import.meta.dirname, '../data/runtime/api_token')
const BACKEND = process.env.ACE_BACKEND_URL ?? 'http://127.0.0.1:8765'

function readToken(): string {
  try {
    return readFileSync(TOKEN_FILE, 'utf8').trim()
  } catch {
    return ''
  }
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: BACKEND,
        changeOrigin: true,
        ws: true, // /api/ws events (authenticated by single-use ticket, not the token)
        configure(proxy) {
          const p = proxy as unknown as { on(ev: 'proxyReq', fn: (req: ClientRequest) => void): void }
          p.on('proxyReq', (req) => req.setHeader('Authorization', `Bearer ${readToken()}`))
        },
      },
    },
  },
  build: { outDir: 'dist', sourcemap: false, target: 'es2022' },
})
