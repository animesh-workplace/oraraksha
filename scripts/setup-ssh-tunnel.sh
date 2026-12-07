#!/usr/bin/env bash
# Helper to verify Server A <-> Server B sshfs/rclone mount and establish an SSH tunnel.
set -euo pipefail

MODE="${1:-help}"
case "$MODE" in
    tunnel)
        TARGET="${2:?Usage: $0 tunnel <user@server-a-host>}"
        echo "Forwarding Server A PostgreSQL (5432) and Redis (6379) to 127.0.0.1 on Server B..."
        exec ssh -NT \
            -o ExitOnForwardFailure=yes \
            -o ServerAliveInterval=30 \
            -o ServerAliveCountMax=3 \
            -L 127.0.0.1:5432:127.0.0.1:5432 \
            -L 127.0.0.1:6379:127.0.0.1:6379 \
            "$TARGET"
        ;;
    mount-sshfs)
        REMOTE_SPEC="${2:?Usage: $0 mount-sshfs <user@server-b:/path/to/data/projects> <local_mount_dir>}"
        LOCAL_DIR="${3:?Usage: $0 mount-sshfs <user@server-b:/path/to/data/projects> <local_mount_dir>}"
        mkdir -p "$LOCAL_DIR"
        echo "Mounting ${REMOTE_SPEC} -> ${LOCAL_DIR} via sshfs..."
        exec sshfs "$REMOTE_SPEC" "$LOCAL_DIR" -o reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,allow_other
        ;;
    *)
        cat <<'EOF'
Usage:
  # Run on Server A (mount Server B's local projects folder):
  ./scripts/setup-ssh-tunnel.sh mount-sshfs oraraksha@server-b:/opt/oraraksha/data/projects /mnt/oraraksha-projects

  # Run on Server B (tunnel Postgres & Redis from Server A to 127.0.0.1):
  ./scripts/setup-ssh-tunnel.sh tunnel oraraksha@server-a
EOF
        ;;
esac
