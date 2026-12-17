import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['icons/medicine.svg', 'icons/sample-pack.svg'],
      workbox: { globPatterns: ['**/*.{html,js,css,woff2,svg,png,webmanifest}'] },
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
})
