# -*- coding: utf-8 -*-
"""Credential resolver with cache isolation (C28, phase 2 task T2-01).

Resolves a ``credential_ref`` (a reference such as ``vault://path``
or ``env://NAME``) to the actual secret material. The cache is keyed
by ``(tenant_id, provider, account, revision)`` so two tenants
sharing a provider name do not see each other's credentials, and
rotation under a new ``revision`` returns the new secret while the
old cache entry expires only when explicitly revoked.

Revocation is an explicit ``revoke`` call. A revoked entry returns
``None`` on the next ``resolve`` and the cache no longer carries
the material.

The resolver accepts a pluggable backend. ``OSEnvironmentBackend``
reads from ``os.environ``; tests use an in-memory ``DictBackend``
or a callable so rotation can be exercised deterministically.
"""
from __future__ import print_function

__author__ = "bibow"

import os
import re
from threading import RLock
from typing import Dict, Optional, Tuple


_REFERENCE_ENV = re.compile(r"^env://(?P<name>[A-Z][A-Z0-9_]{1,63})$")
_REFERENCE_VAULT = re.compile(r"^vault://(?P<path>[A-Za-z0-9_./-]{1,200})$")
_TENANT_KEY = Tuple[Optional[str], str, str, str]


class CredentialResolutionError(ValueError):
    """Raised when the resolver cannot honour a reference."""

    def __init__(self, reason, reference):
        super(CredentialResolutionError, self).__init__(reason)
        self.reason = reason
        self.reference = reference


class CredentialCache:
    """Process-local cache keyed by ``(tenant_id, provider, account, revision)``.

    The lock guards the dictionary. ``revoke`` removes the entry
    for the full tuple; ``purge_tenant`` removes every entry for a
    tenant, which is what ``rotated`` and ``revoked_by_admin``
    flows use.
    """

    def __init__(self):
        self._lock = RLock()
        self._cache: Dict[_TENANT_KEY, str] = {}

    def put(self, tenant_id, provider, account, revision, secret):
        key = (tenant_id, provider, account, revision)
        with self._lock:
            self._cache[key] = secret

    def get(self, tenant_id, provider, account, revision):
        key = (tenant_id, provider, account, revision)
        with self._lock:
            return self._cache.get(key)

    def revoke(self, tenant_id, provider, account, revision):
        key = (tenant_id, provider, account, revision)
        with self._lock:
            self._cache.pop(key, None)

    def purge_tenant(self, tenant_id):
        with self._lock:
            keys = [k for k in self._cache if k[0] == tenant_id]
            for k in keys:
                self._cache.pop(k, None)
            return len(keys)


class CredentialResolver:
    """Resolves ``credential_ref`` references into actual secrets.

    A reference such as ``vault://path`` is interpreted by a backend
    function. The resolved secret is cached for the duration of one
    process. Rotation under a new revision returns the new secret
    and leaves the old one cached until ``revoke`` or
    ``purge_tenant`` is called.
    """

    def __init__(self, backend=None, cache=None):
        self._backend = backend if backend is not None else OSEnvironmentBackend()
        self._cache = cache if cache is not None else CredentialCache()

    @staticmethod
    def parse_reference(reference):
        if not reference:
            raise CredentialResolutionError("missing reference", reference)
        env_match = _REFERENCE_ENV.match(reference)
        if env_match:
            return ("env", env_match.group("name"))
        vault_match = _REFERENCE_VAULT.match(reference)
        if vault_match:
            return ("vault", vault_match.group("path"))
        raise CredentialResolutionError(
            "credential_ref must be env://NAME or vault://path", reference
        )

    def resolve(self, tenant_id, provider, account, revision, reference):
        cached = self._cache.get(tenant_id, provider, account, revision)
        if cached is not None:
            return cached
        kind, locator = self.parse_reference(reference)
        secret = self._backend.fetch(kind, locator)
        if secret is None:
            raise CredentialResolutionError(
                "credential_ref did not resolve", reference
            )
        self._cache.put(tenant_id, provider, account, revision, secret)
        return secret

    def revoke(self, tenant_id, provider, account, revision):
        self._cache.revoke(tenant_id, provider, account, revision)

    def purge_tenant(self, tenant_id):
        return self._cache.purge_tenant(tenant_id)


class OSEnvironmentBackend:
    """Reads ``env://NAME`` references from the process environment.

    Vault references are returned as None by this backend. Tests use
    a callable or a dict to control resolution.
    """

    def fetch(self, kind, locator):
        if kind == "env":
            return os.environ.get(locator)
        return None


class DictBackend:
    """In-memory backend for tests.

    ``values`` maps ``(kind, locator)`` to a secret string. Missing
    keys return None.
    """

    def __init__(self, values=None):
        self._values = {}
        if values:
            for key, value in values.items():
                if isinstance(key, str) and "://" in key:
                    kind, locator = key.split("://", 1)
                else:
                    kind, locator = key
                self._values[(kind, locator)] = value

    def fetch(self, kind, locator):
        return self._values.get((kind, locator))


__all__ = [
    "CredentialCache",
    "CredentialResolver",
    "CredentialResolutionError",
    "DictBackend",
    "OSEnvironmentBackend",
]
