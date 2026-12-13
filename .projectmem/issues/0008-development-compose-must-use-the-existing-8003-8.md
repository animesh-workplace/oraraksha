# #0008 Development Compose must use the existing 8003/8004 ports and /oraraksha base path so the outer Nginx proxy serves it

- 2026-12-13T09:22:07Z `issue`: Development Compose must use the existing 8003/8004 ports and /oraraksha base path so the outer Nginx proxy serves it [deploy/standalone/compose.dev.yml]
- 2026-12-13T09:22:24Z `attempt`: Aligned dev Compose with the existing 8003/8004 loopback ports and /oraraksha subpath expected by outer Nginx; validating before switching stacks. [deploy/standalone/compose.dev.yml] (partial)
- 2026-12-13T09:24:25Z `attempt`: Started dev Compose on loopback 8003/8004 with /oraraksha base path; 10.10.6.80/oraraksha and proxied API both return HTTP 200; standalone services are stopped. [deploy/standalone/compose.dev.yml] (worked)
- 2026-12-13T09:24:25Z `fix`: Replaced the standalone containers with the source-mounted dev stack on the production proxy ports and subpath. [deploy/standalone/compose.dev.yml]
