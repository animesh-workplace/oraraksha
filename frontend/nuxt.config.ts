export default defineNuxtConfig({
  compatibilityDate: '2025-07-15',
  future: {
    compatibilityVersion: 4,
  },
  devtools: { enabled: false },
  telemetry: false,
  ssr: process.env.NUXT_SSR !== 'false',
  app: {
    baseURL: process.env.NUXT_APP_BASE_URL || '/oraraksha/',
    head: {
      htmlAttrs: { lang: 'en' },
      title: 'OraRaksha — Precision Oral Oncology Sequencing & Reporting',
      meta: [
        { charset: 'utf-8' },
        { name: 'viewport', content: 'width=device-width, initial-scale=1' },
        {
          name: 'description',
          content:
            'OraRaksha is a targeted sequencing somatic and germline variant analysis platform powered by Snakemake, Pixi, FastAPI, and Nuxt.',
        },
      ],
      link: [
        {
          rel: 'icon',
          type: 'image/svg+xml',
          href: `${(process.env.NUXT_APP_BASE_URL || '/oraraksha/').replace(/\/?$/, '/')}favicon.svg`,
        },
      ],
    },
  },
  css: [
    '@fontsource/instrument-serif/400.css',
    '@fontsource/instrument-serif/400-italic.css',
    '@fontsource/ibm-plex-sans/400.css',
    '@fontsource/ibm-plex-sans/500.css',
    '@fontsource/ibm-plex-sans/600.css',
    '@fontsource/ibm-plex-sans/700.css',
    '@fontsource/ibm-plex-mono/400.css',
    '@fontsource/ibm-plex-mono/500.css',
    '~/assets/css/main.css',
  ],
  runtimeConfig: {
    public: {
      apiBase: process.env.NUXT_PUBLIC_API_BASE || '/oraraksha/api',
      desktopMode: process.env.NUXT_PUBLIC_DESKTOP_MODE === 'true',
    },
  },
  nitro: {
    preset: process.env.NITRO_PRESET || 'bun',
  },
})
