#!/usr/bin/env bash
# Layer-1 smoke test (Linux/Docker, runs on GitHub-hosted runners):
# proves the bundled rclone + fuse3 + credential_process plumbing mounts an S3 bucket READ-ONLY,
# exposes executable bits, and that writes fail. Uses a throwaway MinIO as the S3 server.
# Usage: rclone_mount_smoke.sh <rootfs-image>   (default oraraksha-wsl-rootfs:build)
set -euo pipefail
IMAGE="${1:-oraraksha-wsl-rootfs:build}"
NET="orasmoke-$$"
docker network create "$NET" >/dev/null
cleanup() { docker rm -f orasmoke-minio orasmoke-test >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker run -d --name orasmoke-minio --network "$NET" \
  -e RUSTFS_ACCESS_KEY=smokeadmin -e RUSTFS_SECRET_KEY=smokeadmin-secret \
  -e RUSTFS_VOLUMES=/tmp/data -e RUSTFS_ADDRESS=0.0.0.0:9000 \
  rustfs/rustfs:1.0.7 >/dev/null
for i in $(seq 1 30); do
  docker run --rm --network "$NET" curlimages/curl -sf http://orasmoke-minio:9000/health >/dev/null && break
  sleep 1
done

docker run --name orasmoke-test --network "$NET" --device /dev/fuse --cap-add SYS_ADMIN \
  --security-opt apparmor:unconfined --user root "$IMAGE" bash -euxc '
export RCLONE_S3_PROVIDER=Other RCLONE_S3_ENDPOINT=http://orasmoke-minio:9000 RCLONE_S3_REGION=us-east-1
# seed bucket (admin creds, seed step only)
RCLONE_S3_ACCESS_KEY_ID=smokeadmin RCLONE_S3_SECRET_ACCESS_KEY=smokeadmin-secret rclone mkdir :s3:oraraksha-bucket
echo hello > /tmp/ref.txt; printf "#!/bin/sh\necho tool-ok\n" > /tmp/tool.sh
RCLONE_S3_ACCESS_KEY_ID=smokeadmin RCLONE_S3_SECRET_ACCESS_KEY=smokeadmin-secret rclone copyto /tmp/ref.txt :s3:oraraksha-bucket/hg38/ref.txt
RCLONE_S3_ACCESS_KEY_ID=smokeadmin RCLONE_S3_SECRET_ACCESS_KEY=smokeadmin-secret rclone copyto /tmp/tool.sh :s3:oraraksha-bucket/mapinsights/tool.sh

# credentials delivered the same way the app does it: credential_process + env_auth
mkdir -p /run/oraraksha /mnt/oraraksha-resources /app/data-local/rclone-cache
printf "{\"Version\":1,\"AccessKeyId\":\"smokeadmin\",\"SecretAccessKey\":\"smokeadmin-secret\",\"Expiration\":\"2099-01-01T00:00:00Z\"}" > /run/oraraksha/cred.json
printf "[profile oraraksha]\ncredential_process = cat /run/oraraksha/cred.json\n" > /run/oraraksha/aws-config
env RCLONE_S3_ENV_AUTH=true AWS_SDK_LOAD_CONFIG=1 AWS_CONFIG_FILE=/run/oraraksha/aws-config AWS_PROFILE=oraraksha \
  rclone mount :s3:oraraksha-bucket /mnt/oraraksha-resources --read-only --allow-other \
  --vfs-cache-mode full --vfs-cache-max-size 1G --cache-dir /app/data-local/rclone-cache \
  --file-perms 0555 --dir-perms 0555 --daemon --daemon-wait 30s

mountpoint -q /mnt/oraraksha-resources
test "$(cat /mnt/oraraksha-resources/hg38/ref.txt)" = hello
test -x /mnt/oraraksha-resources/mapinsights/tool.sh
if touch /mnt/oraraksha-resources/should-fail 2>/dev/null; then echo "FAIL: mount is writable"; exit 1; fi
echo SMOKE-OK
'
