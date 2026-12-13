# #0004 Upload stepper overlay blocks navbar and sidebar navigation, including License and My Analysis

- 2026-12-13T08:52:21Z `issue`: Upload stepper overlay blocks navbar and sidebar navigation, including License and My Analysis [frontend/app/pages/index.vue:265]
- 2026-12-13T08:53:55Z `attempt`: Moved the blurred upload-flow overlay below the sticky navbar so header navigation stays clickable; rebuilding the web image to publish the change. [frontend/app/pages/index.vue] (partial)
- 2026-12-13T08:55:06Z `attempt`: Rebuilt and recreated the standalone web container successfully; navbar is above the now below-header stepper overlay (z-30 header vs z-20 overlay). [frontend/app/pages/index.vue:265] (worked)
- 2026-12-13T08:55:06Z `fix`: Moved the upload stepper/backdrop below the sticky header and published the updated web image. [frontend/app/pages/index.vue:265]
