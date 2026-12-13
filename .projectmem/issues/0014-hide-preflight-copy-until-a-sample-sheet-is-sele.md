# #0014 Hide preflight copy until a sample sheet is selected, remove paired preview vertical lift, and distinguish the workflow/input card background from the outer page.

- 2026-12-13T13:12:58Z `issue`: Hide preflight copy until a sample sheet is selected, remove paired preview vertical lift, and distinguish the workflow/input card background from the outer page. [frontend/app/pages/index.vue]
- 2026-12-13T13:14:00Z `attempt`: Removed the no-file upload status, changed paired preview hover to horizontal-only spread, and tinted the workflow/input UCard indigo. Rebuilt successfully; public page and API return 200. [frontend/app/pages/index.vue] (worked)
- 2026-12-13T13:14:01Z `fix`: Empty-state helper copy is hidden until a sheet is selected; paired previews no longer lift; workflow/input panel has a subtle indigo tint.
