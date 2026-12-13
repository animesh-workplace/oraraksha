# #0020 API and worker fail to start because their tmpfs mounts target /home/appuser beneath the read-only host /home bind mount. Docker cannot create the nested mountpoint.

- 2026-12-13T14:17:00Z `issue`: API and worker fail to start because their tmpfs mounts target /home/appuser beneath the read-only host /home bind mount. Docker cannot create the nested mountpoint. [deploy/standalone/compose.yml]
- 2026-12-13T14:17:53Z `attempt`: Removed tmpfs mounts nested under the read-only host /home bind and set HOME=/tmp for API and worker. Compose validates with HOST_HOME unset, stack starts, and page/API health return HTTP 200. [deploy/standalone/compose.yml] (worked)
- 2026-12-13T14:17:57Z `fix`: Fixed API and worker startup by avoiding tmpfs mounts beneath the read-only host /home bind. Both containers use /tmp as HOME. Restarted successfully without HOST_HOME; public page and API health return HTTP 200. [deploy/standalone/compose.yml]
