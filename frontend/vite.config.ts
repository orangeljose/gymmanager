import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'
import { sentryVitePlugin } from '@sentry/vite-plugin'
import path from 'path'

export default defineConfig(({ mode }) => {
  // Carga también variables sin prefijo VITE_ (por ejemplo SENTRY_AUTH_TOKEN)
  // desde .env.local. Nunca se exponen al bundle del navegador.
  const env = loadEnv(mode, process.cwd(), '')

  // En desarrollo el túnel de Sentry también se proxya, para probar sin
  // ad-blockers. En producción lo resuelve el route de vercel.json.
  const sentryDsn = env.VITE_SENTRY_DSN?.match(/^https:\/\/[^@]+@([^/]+)\/(\d+)$/)

  return {
    build: {
      // Sentry sube los source maps y los elimina de dist: no quedan públicos.
      sourcemap: 'hidden',
    },
    plugins: [
      react(),
      VitePWA({
        registerType: 'autoUpdate',
        workbox: {
          globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
          runtimeCaching: [
            {
              urlPattern: /^https:\/\/api\.gymmanager\.com\/api.*/i,
              handler: 'NetworkFirst',
              options: {
                cacheName: 'api-cache',
                expiration: {
                  maxEntries: 100,
                  maxAgeSeconds: 60 * 60 * 24 // 24 hours
                }
              }
            },
            {
              urlPattern: /^https:\/\/firebasestorage\.googleapis\.com.*/i,
              handler: 'CacheFirst',
              options: {
                cacheName: 'images-cache',
                expiration: {
                  maxEntries: 200,
                  maxAgeSeconds: 60 * 60 * 24 * 30 // 30 days
                }
              }
            }
          ]
        },
        includeAssets: ['favicon.svg', 'screenshots/*.png'],
        manifest: {
          name: 'GoatGym',
          short_name: 'GoatGym',
          description: 'GoatGym - Administra tu gimnasio',
          theme_color: '#F73F08',
          background_color: '#FFFFFF',
          display: 'standalone',
          orientation: 'portrait',
          scope: '/',
          start_url: '/',
          icons: [
            {
              src: 'pwa-192x192.png',
              sizes: '192x192',
              type: 'image/png',
              purpose: 'any'
            },
            {
              src: 'pwa-512x512.png',
              sizes: '512x512',
              type: 'image/png',
              purpose: 'any'
            },
            {
              src: 'pwa-512x512.png',
              sizes: '512x512',
              type: 'image/png',
              purpose: 'maskable'
            }
          ],
          screenshots: [
            {
              src: 'screenshots/dashboard-wide.png',
              sizes: '1280x720',
              type: 'image/png',
              form_factor: 'wide',
              label: 'GoatGym - Panel principal'
            },
            {
              src: 'screenshots/mobile.png',
              sizes: '390x844',
              type: 'image/png',
              form_factor: 'narrow',
              label: 'GoatGym - Vista movil'
            }
          ]
        }
      }),
      sentryVitePlugin({
        org: env.SENTRY_ORG || 'orangeljp',
        project: env.SENTRY_PROJECT || 'goatgym-frontend',
        authToken: env.SENTRY_AUTH_TOKEN,
        // Sin token (builds locales sin credenciales) el plugin no rompe el build.
        disable: !env.SENTRY_AUTH_TOKEN,
        telemetry: false,
        sourcemaps: {
          filesToDeleteAfterUpload: ['./dist/**/*.map'],
        },
      }),
    ],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
        '@/components': path.resolve(__dirname, './src/components'),
        '@/pages': path.resolve(__dirname, './src/pages'),
        '@/hooks': path.resolve(__dirname, './src/hooks'),
        '@/services': path.resolve(__dirname, './src/services'),
        '@/types': path.resolve(__dirname, './src/types'),
        '@/utils': path.resolve(__dirname, './src/utils'),
        '@/store': path.resolve(__dirname, './src/store')
      }
    },
    server: {
      port: 3000,
      proxy: {
        '/api': {
          target: 'http://localhost:5000',
          changeOrigin: true
        },
        ...(sentryDsn
          ? {
              '/sentry-tunnel': {
                target: `https://${sentryDsn[1]}`,
                changeOrigin: true,
                rewrite: (path: string) =>
                  path.replace('/sentry-tunnel', `/api/${sentryDsn[2]}/envelope/`),
              },
            }
          : {}),
      }
    }
  }
})
