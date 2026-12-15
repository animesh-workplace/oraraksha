"""CLI utilities (password hashing for .env ADMIN_PASSWORD_HASH)."""
from __future__ import annotations

import argparse
import getpass

from app.auth.security import hash_password


def _key_cmd(args: argparse.Namespace) -> None:
    from datetime import timedelta

    from sqlalchemy import select

    from app.db.base import Base
    from app.db.models import AccessKey
    from app.db.session import SessionLocal, engine
    from app.services import license as lic

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if args.kcmd == "create":
            days = args.days if args.days else (args.months * 30 if args.months else None)
            raw = lic.generate_key()
            db.add(
                AccessKey(
                    key_hash=lic.hash_key(raw),
                    label=args.label,
                    expires_at=(lic.now() + timedelta(days=days)) if days else None,
                    max_analyses=args.max_analyses,
                    max_activations=args.max_activations,
                )
            )
            db.commit()
            print(raw)
        elif args.kcmd == "list":
            for k in db.execute(select(AccessKey)).scalars():
                print(k.id, k.status, k.label, k.expires_at, f"{k.used_analyses}/{k.max_analyses}")
        elif args.kcmd == "revoke":
            revoked_key = db.get(AccessKey, args.id)
            if revoked_key is None:
                raise SystemExit("Key not found")
            revoked_key.status = "revoked"
            db.commit()
            print("revoked", revoked_key.id)


def main() -> None:
    parser = argparse.ArgumentParser(prog="oraraksha-cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hash-password", help="Generate PBKDF2-SHA256 hash for ADMIN_PASSWORD_HASH")
    key = sub.add_parser("key", help="Manage desktop access keys")
    ksub = key.add_subparsers(dest="kcmd", required=True)
    kc = ksub.add_parser("create", help="Create an access key (printed once)")
    kc.add_argument("--label", default="")
    kc.add_argument("--days", type=int, default=None)
    kc.add_argument("--months", type=int, default=None)
    kc.add_argument("--max-analyses", type=int, default=None)
    kc.add_argument("--max-activations", type=int, default=1)
    ksub.add_parser("list", help="List keys")
    kr = ksub.add_parser("revoke", help="Revoke a key by id")
    kr.add_argument("id", type=int)
    args = parser.parse_args()
    if args.cmd == "key":
        _key_cmd(args)
        return
    if args.cmd == "hash-password":
        pw = getpass.getpass("Admin password: ")
        pw2 = getpass.getpass("Confirm password: ")
        if not pw or pw != pw2:
            raise SystemExit("Passwords empty or do not match.")
        print(hash_password(pw))


if __name__ == "__main__":
    main()
