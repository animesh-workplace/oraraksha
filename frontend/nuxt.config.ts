export default defineNuxtConfig({
  compatibilityDate: '2025-07-15',
  future: {
    compatibilityVersion: 4,
  },
  devtools: { enabled: false },
  telemetry: false,
  modules: ['@nuxt/ui'],
  colorMode: {
    preference: 'light',
    fallback: 'light',
  },
  ssr: process.env.NUXT_SSR !== 'false',
  app: {
    baseURL: process.env.NUXT_APP_BASE_URL || '/',
    head: {
      htmlAttrs: { lang: 'en' },
      title: 'OraRaksha — Standalone Sequencing & Variant Explorer',
      meta: [
        { charset: 'utf-8' },
        { name: 'viewport', content: 'width=device-width, initial-scale=1' },
      ],
      link: [
        {
          rel: 'icon',
          type: 'image/svg+xml',
          href: `${(process.env.NUXT_APP_BASE_URL || '/').replace(/\/?$/, '/')}favicon.svg`,
        },
      ],
    },
  },
  css: ['~/assets/css/main.css'],
  runtimeConfig: {
    public: {
      apiBase: process.env.NUXT_PUBLIC_API_BASE || '/api',
      wsOrigin: process.env.NUXT_PUBLIC_WS_ORIGIN || 'ws://127.0.0.1:8089',
      desktopMode: process.env.NUXT_PUBLIC_DESKTOP_MODE === 'true',
      standaloneMode: process.env.NUXT_PUBLIC_STANDALONE_MODE !== 'false',
    },
  },
  nitro: {
    preset: process.env.NITRO_PRESET || 'bun',
  },
})
