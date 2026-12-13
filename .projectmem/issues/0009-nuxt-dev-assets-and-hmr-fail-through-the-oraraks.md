# #0009 Nuxt dev assets and HMR fail through the /oraraksha proxy, leaving theme, workflow interactions, and FilePond unhydrated

- 2026-12-13T09:33:11Z `issue`: Nuxt dev assets and HMR fail through the /oraraksha proxy, leaving theme, workflow interactions, and FilePond unhydrated [deploy/standalone/compose.dev.yml]
- 2026-12-13T09:36:25Z `attempt`: Configured Nuxt error channel beneath /oraraksha, forwarded frontend HMR upgrades in host Nginx, validated/reloaded Nginx, and recreated the dev web service; checking proxy hydration now. [frontend/nuxt.config.ts] (partial)
- 2026-12-13T09:49:32Z `attempt`: Verified error badge JS and Nuxt entry return 200 with JavaScript MIME, Vite client returns 200, HMR returns 101 with Vite connected frame through /oraraksha, and dev logs confirm HMR updates. [frontend/nuxt.config.ts] (worked)
- 2026-12-13T09:49:32Z `fix`: Scoped Nuxt dev error channel to the /oraraksha base path and forwarded WebSocket upgrades through host Nginx; verified the dev route assets and HMR handshake through the public proxy.
