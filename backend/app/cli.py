"""CLI utilities (password hashing for .env ADMIN_PASSWORD_HASH)."""
from __future__ import annotations

import argparse
import getpass

from app.auth.security import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(prog="oraraksha-cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hash-password", help="Generate PBKDF2-SHA256 hash for ADMIN_PASSWORD_HASH")
    args = parser.parse_args()
    if args.cmd == "hash-password":
        pw = getpass.getpass("Admin password: ")
        pw2 = getpass.getpass("Confirm password: ")
        if not pw or pw != pw2:
            raise SystemExit("Passwords empty or do not match.")
        print(hash_password(pw))


if __name__ == "__main__":
    main()
