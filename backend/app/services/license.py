"""Licensing: key hashing, Ed25519-signed leases, quota/expiry logic, RustFS STS minting."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, overload

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import AccessKey, Activation, AnalysisConsumption


def now() -> datetime:
    return datetime.now(timezone.utc)


@overload
def as_utc(dt: datetime) -> datetime: ...


@overload
def as_utc(dt: None) -> None: ...


def as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def deny(code: str, message: str, status: int = 403) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


# ---------- keys ----------
def generate_key() -> str:
    raw = secrets.token_hex(10).upper()
    return "ORK-" + "-".join(raw[i : i + 5] for i in range(0, 20, 5))


def hash_key(key: str) -> str:
    norm = key.strip().upper()
    return hmac.new(settings.secret_key.encode(), norm.encode(), hashlib.sha256).hexdigest()


# ---------- signing ----------
def _private_key() -> Ed25519PrivateKey:
    seed_hex = settings.license_signing_key.strip()
    seed = bytes.fromhex(seed_hex) if seed_hex else hashlib.sha256(b"oraraksha-license|" + settings.secret_key.encode()).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def public_key_b64() -> str:
    raw = _private_key().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return base64.b64encode(raw).decode()


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign_token(payload: dict[str, Any]) -> str:
    body = _b64u(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _private_key().sign(body.encode())
    return f"{body}.{_b64u(sig)}"


def verify_token(token: str) -> dict[str, Any]:
    try:
        body, sig = token.split(".", 1)
        _private_key().public_key().verify(_b64u_dec(sig), body.encode())
        return json.loads(_b64u_dec(body))
    except (ValueError, InvalidSignature, json.JSONDecodeError):
        raise deny("invalid_lease", "Invalid license lease.") from None


# ---------- state checks ----------
def remaining(key: AccessKey) -> int | None:
    if key.max_analyses is None:
        return None
    return max(0, key.max_analyses - key.used_analyses)


def check_usable(key: AccessKey, *, require_quota: bool = False) -> None:
    if key.status != "active":
        raise deny("revoked", "This access key has been revoked.")
    exp = as_utc(key.expires_at)
    if exp is not None and exp <= now():
        raise deny("expired", "This access key has expired.")
    if require_quota and key.max_analyses is not None and key.used_analyses >= key.max_analyses:
        raise deny("quota_exhausted", "This access key has no analyses remaining.")


def find_key(db: Session, raw_key: str) -> AccessKey:
    key = db.execute(select(AccessKey).where(AccessKey.key_hash == hash_key(raw_key))).scalar_one_or_none()
    if key is None:
        raise deny("invalid_key", "Invalid access key.")
    return key


def issue_lease(key: AccessKey, fingerprint: str) -> tuple[str, datetime]:
    exp = now() + timedelta(hours=settings.license_lease_hours)
    kexp = as_utc(key.expires_at)
    if kexp is not None and kexp < exp:
        exp = kexp
    payload = {
        "kid": key.id,
        "fp": fingerprint,
        "iat": int(now().timestamp()),
        "exp": int(exp.timestamp()),
        "remaining": remaining(key),
        "key_expires": kexp.isoformat() if kexp else None,
    }
    return sign_token(payload), exp


def activate(db: Session, raw_key: str, fingerprint: str) -> AccessKey:
    key = find_key(db, raw_key)
    check_usable(key)
    acts = list(key.activations)
    mine = next((a for a in acts if a.machine_fingerprint == fingerprint), None)
    if mine is None:
        if len(acts) >= key.max_activations:
            raise deny("activation_limit", "This key is already activated on the maximum number of machines.")
        db.add(Activation(key_id=key.id, machine_fingerprint=fingerprint))
    else:
        mine.last_seen = now()
    db.commit()
    return key


def key_from_lease(db: Session, lease: str) -> tuple[AccessKey, dict[str, Any]]:
    payload = verify_token(lease)
    key = db.get(AccessKey, payload.get("kid"))
    if key is None:
        raise deny("invalid_key", "Invalid access key.")
    fp = payload.get("fp", "")
    act = next((a for a in key.activations if a.machine_fingerprint == fp), None)
    if act is None:
        raise deny("not_activated", "This machine is not activated for the key.")
    act.last_seen = now()
    return key, payload


def consume(db: Session, key: AccessKey, project_ref: str) -> None:
    """Atomically consume one analysis (idempotent per project_ref)."""
    existing = db.execute(
        select(AnalysisConsumption).where(
            AnalysisConsumption.key_id == key.id, AnalysisConsumption.project_ref == project_ref
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    check_usable(key)  # status + expiry give specific errors
    res = db.execute(
        update(AccessKey)
        .where(
            AccessKey.id == key.id,
            AccessKey.status == "active",
            (AccessKey.max_analyses.is_(None)) | (AccessKey.used_analyses < AccessKey.max_analyses),
        )
        .values(used_analyses=AccessKey.used_analyses + 1)
    )
    if getattr(res, "rowcount", 0) == 0:
        db.rollback()
        raise deny("quota_exhausted", "This access key has no analyses remaining.")
    db.add(AnalysisConsumption(key_id=key.id, project_ref=project_ref))
    try:
        db.commit()
    except IntegrityError:  # concurrent duplicate for the same project_ref
        db.rollback()
    db.refresh(key)


# ---------- RustFS STS ----------
def _read_only_policy() -> dict[str, Any]:
    b = settings.rustfs_bucket
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"],
                "Resource": [f"arn:aws:s3:::{b}", f"arn:aws:s3:::{b}/*"],
            }
        ],
    }


def mint_bucket_credentials() -> dict[str, Any]:
    """Mint short-lived, read-only credentials through RustFS STS AssumeRole."""
    if not (settings.rustfs_endpoint and settings.rustfs_sts_access_key and settings.rustfs_sts_secret_key):
        raise deny("storage_unconfigured", "Bucket credential service is not configured.", 503)
    import boto3  # lazy: only needed on the license server

    sts = boto3.client(
        "sts",
        endpoint_url=settings.rustfs_endpoint,
        aws_access_key_id=settings.rustfs_sts_access_key,
        aws_secret_access_key=settings.rustfs_sts_secret_key,
        region_name=settings.rustfs_region,
    )
    r = sts.assume_role(
        RoleArn="arn:aws:iam::rustfs:role/oraraksha-readonly",
        RoleSessionName="oraraksha-desktop",
        DurationSeconds=max(900, settings.license_cred_seconds),
        Policy=json.dumps(_read_only_policy()),
    )
    c = r["Credentials"]
    return {
        "endpoint": settings.rustfs_endpoint,
        "bucket": settings.rustfs_bucket,
        "region": settings.rustfs_region,
        "access_key_id": c["AccessKeyId"],
        "secret_access_key": c["SecretAccessKey"],
        "session_token": c["SessionToken"],
        "expires_at": c["Expiration"].isoformat(),
    }
