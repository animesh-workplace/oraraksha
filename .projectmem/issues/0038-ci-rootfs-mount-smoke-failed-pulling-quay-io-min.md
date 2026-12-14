# #0038 CI rootfs-mount-smoke failed pulling quay.io/minio/minio:latest with 401 Unauthorized

- 2026-12-14T23:19:56Z `issue`: CI rootfs-mount-smoke failed pulling quay.io/minio/minio:latest with 401 Unauthorized [tests/e2e/rclone_mount_smoke.sh:15]
- 2026-12-14T23:19:56Z `fix`: Switched smoke test S3 server from quay.io/minio/minio to rustfs/rustfs:1.0.7 with /health check [tests/e2e/rclone_mount_smoke.sh:15]
