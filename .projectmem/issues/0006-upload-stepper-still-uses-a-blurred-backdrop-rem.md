# #0006 Upload stepper still uses a blurred backdrop; remove the blur effect while retaining navbar access

- 2026-12-13T08:59:12Z `issue`: Upload stepper still uses a blurred backdrop; remove the blur effect while retaining navbar access [frontend/app/pages/index.vue:265]
- 2026-12-13T09:00:32Z `attempt`: Removed backdrop blur from the upload-area overlay and stepper cards; checking the updated page build. [frontend/app/pages/index.vue] (partial)
- 2026-12-13T09:06:11Z `attempt`: Removed backdrop blur from the stepper backdrop and cards, rebuilt the standalone web image, and confirmed /oraraksha/ returns HTTP 200. [frontend/app/pages/index.vue:265] (worked)
- 2026-12-13T09:06:11Z `fix`: Removed blur from the upload area and published the updated UI in the standalone web container. [frontend/app/pages/index.vue:265]
