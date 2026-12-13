# #0007 Upload stepper overlay hides controls behind a checking-license banner; remove blur and glass/floating card styling

- 2026-12-13T09:15:47Z `issue`: Upload stepper overlay hides controls behind a checking-license banner; remove blur and glass/floating card styling [frontend/app/pages/index.vue:265]
- 2026-12-13T09:18:45Z `attempt`: Removed the full page backdrop and made the upload stepper normal-flow; made workflow/input surfaces opaque and static, moved the license banner into document flow, and suppressed Tauri-only checking UI on web. [frontend/app/pages/index.vue] (partial)
- 2026-12-13T09:19:53Z `attempt`: The in-flow stepper wrapper change left a mismatched closing tag; Nuxt HMR reports Element is missing end tag and the page returns HTTP 500. [frontend/app/pages/index.vue:265] (failed)
- 2026-12-13T09:20:14Z `attempt`: Corrected the section closing tag reported by Nuxt HMR; waiting for the template to recompile. [frontend/app/pages/index.vue:265] (partial)
- 2026-12-13T09:24:24Z `attempt`: Moved the upload stepper into page flow; removed the backdrop and navbar blur, made workflow/input panels opaque and static, and hid Tauri-only checking status on web. The proxy page shows Download Template and no checking banner. [frontend/app/pages/index.vue] (worked)
- 2026-12-13T09:24:24Z `fix`: Removed the upload overlay and floating/glass card styling; the sample-sheet control is no longer covered by license checking. [frontend/app/pages/index.vue]
