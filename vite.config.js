import { defineConfig, loadEnv } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig(({ mode }) => {
  const { VITE_API_PROXY_TARGET } = loadEnv(mode, process.cwd(), 'VITE_')
  return {
    server: {
      proxy: {
        '/api/v1': { target: VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000' },
      },
    },
    plugins: [
      tailwindcss(),
      VitePWA({
        registerType: 'autoUpdate',
        includeAssets: ['icons/medicine.svg', 'icons/sample-pack.svg', 'sw-push.js'],
        workbox: {
          importScripts: ['/sw-push.js'],
          globPatterns: ['**/*.{html,js,css,woff2,svg,png,webmanifest}'],
          navigateFallbackDenylist: [/^\/api\/v1(?:[/?]|$)/],
          runtimeCaching: [{
            urlPattern: /\/api\/v1(?:[/?]|$)/,
            handler: 'NetworkOnly',
            options: { fetchOptions: { cache: 'no-store' } },
          }],
        },
        manifest: {
          name: 'Medicine Assistant',
          short_name: 'Medicine',
          start_url: './',
          display: 'standalone',
          orientation: 'portrait',
          theme_color: '#F8DFCF',
          background_color: '#F8DFCF',
          icons: [
            { src: 'icons/icon-192.png', sizes: '192x192', type: 'image/png' },
            { src: 'icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' },
          ],
        },
      }),
    ],
  }
})
