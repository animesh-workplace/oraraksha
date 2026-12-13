# #0019 HOST_HOME is required for Compose because the host-home bind mount has no interpolation fallback, despite the container environment defaulting HOST_HOME to /home.

- 2026-12-13T14:07:50Z `issue`: HOST_HOME is required for Compose because the host-home bind mount has no interpolation fallback, despite the container environment defaulting HOST_HOME to /home. [deploy/standalone/compose.yml]
- 2026-12-13T14:08:08Z `attempt`: Added /home fallbacks to both host-home bind mounts. Verified docker compose config resolves successfully with HOST_HOME unset and mounts /home to /home. [deploy/standalone/compose.yml] (worked)
- 2026-12-13T14:08:11Z `fix`: HOST_HOME no longer has to be exported before Compose. Host-home bind mounts now default to /home, matching the service environment fallback; docker compose config validates with HOST_HOME unset. [deploy/standalone/compose.yml]
