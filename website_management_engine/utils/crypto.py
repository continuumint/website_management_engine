# -*- coding: utf-8 -*-
"""HMAC fingerprints and tenant-secret resolution.

Contact payloads are fingerprinted and immediately discarded: the
engine stores the HMAC only, never the confirmed fields (E-PII-01).
Tenant key material is resolved from a stored secret *reference* via
the gateway secret resolver; the reference itself is not a secret.
"""
from __future__ import print_function

__author__ = "bibow"

import hashlib
import hmac as _hmac
import json
from typing import Any

from .errors import TENANT_SECRET_REQUIRED, EngineError

# sha256 hex digest length for HMAC-SHA256.
HMAC_HEX_LENGTH = 64


def canonical_json(payload: Any) -> bytes:
    """Deterministic serialization for fingerprints and dedupe hashes.

    Key order must not influence the fingerprint: replay retries with
    equal content but a different dict insertion order must compare
    equal.
    """
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def content_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def hmac_payload(key: bytes, payload: Any) -> str:
    """HMAC-SHA256 hex digest over the canonical serialization."""
    return _hmac.new(key, canonical_json(payload), hashlib.sha256).hexdigest()


def resolve_hmac_key(tenant: dict) -> bytes:
    """Resolve the tenant's HMAC key material from its secret reference.

    ``Config.SECRET_RESOLVER`` (gateway-injected) is tried first; the
    environment variable named by the reference is the fallback used in
    fixtures. Missing key material is a configuration error, not a
    write failure: the mutation refuses with ``TENANT_SECRET_REQUIRED``
    so no key-less fingerprint is ever recorded.
    """
    reference = (tenant or {}).get("hmac_secret_ref") or ""
    if not reference:
        raise EngineError(
            TENANT_SECRET_REQUIRED,
            "tenant has no HMAC secret reference recorded",
        )
    import os

    from ..handlers.config import Config

    resolver = Config.SECRET_RESOLVER
    if resolver is not None:
        key = resolver(reference)
    else:
        key = os.environ.get(reference)
    if key is None:
        raise EngineError(
            TENANT_SECRET_REQUIRED,
            f"secret reference {reference!r} could not be resolved",
        )
    return key if isinstance(key, bytes) else str(key).encode("utf-8")


__all__ = ["canonical_json", "content_hash", "hmac_payload", "resolve_hmac_key"]
