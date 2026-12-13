# #0005 Add a separate local Compose stack with frontend HMR and FastAPI reload, without rebuilding the production containers

- 2026-12-13T08:59:12Z `issue`: Add a separate local Compose stack with frontend HMR and FastAPI reload, without rebuilding the production containers [deploy/standalone/compose.dev.yml]
- 2026-12-13T09:00:24Z `attempt`: Added compose.dev.yml with source mounts, Nuxt dev/HMR, and Uvicorn reload; removed blur utilities from the upload backdrop and cards. Validating the stack now. [deploy/standalone/compose.dev.yml] (partial)
- 2026-12-13T09:02:28Z `attempt`: Initial dev web container exits after Nuxt reports ready with ENOENT opening /app/frontend/dist; investigating the watcher failure. [deploy/standalone/compose.dev.yml] (failed)
- 2026-12-13T09:04:29Z `attempt`: Changed the dev frontend mounts to sync app/server/public/config only, excluding the host-only dist symlink; restarting Nuxt to confirm. [deploy/standalone/compose.dev.yml] (partial)
- 2026-12-13T09:05:19Z `attempt`: Nuxt dev container stays up with source-only mounts and responds HTTP 200 on localhost:18003; API health is 200 on 18004. [deploy/standalone/compose.dev.yml] (worked)
- 2026-12-13T09:05:20Z `fix`: Added and started the separate source-mounted development Compose stack with Nuxt HMR and Uvicorn autoreload. [deploy/standalone/compose.dev.yml]
