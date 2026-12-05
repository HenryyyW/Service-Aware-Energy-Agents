import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 3000,
    host: '0.0.0.0',
    // The backend writes run artifacts (experiments/*/, results/, data/schemas/)
    // into the watched repo root. Every write triggered a full Vite page reload
    // that destroyed the in-flight generated-scenario preview (MVP walkthrough D1).
    // Ignore those output paths so edits to source still HMR/reload but artifact
    // writes do not. Patterns cover both paths relative to the frontend root and
    // paths under the repo root, and stay valid once Backend/Sim A moves run
    // outputs outside the checkout.
    watch: {
      ignored: [
        '**/experiments/**',
        '**/results/**',
        '**/data/schemas/**',
        '**/reports/**',
        '../experiments/**',
        '../results/**',
        '../data/schemas/**',
        '../reports/**',
      ],
    },
    proxy: {
      '/api': {
        // 'api' only resolves inside docker compose; local dev defaults to
        // the loopback backend (README: port 8001). Override with
        // VITE_API_PROXY_TARGET when needed.
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
      '/ws': {
        // WebSocket proxy for real-time simulation updates. Must be proxied
        // on the production preview (:4173) so the canvas's WebSocket
        // reaches the backend instead of hanging against the dev server.
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001',
        ws: true,
        changeOrigin: true,
      },
    },
  },
  // `vite preview` (npm run serve) does not inherit `server.proxy`, so the
  // preview build could not reach a local backend at all — every /api call
  // 404ed and the UI only ever showed its empty/error states.
  preview: {
    port: 4173,
    host: '0.0.0.0',
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001',
        changeOrigin: true,
      },
      '/ws': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8001',
        ws: true,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
    rollupOptions: {
      output: {
        manualChunks: {
          vendor: ['react', 'react-dom', 'react-router-dom'],
          charts: ['recharts'],
          ui: ['lucide-react'],
          maplibre: ['maplibre-gl'],
        },
      },
    },
  },
})