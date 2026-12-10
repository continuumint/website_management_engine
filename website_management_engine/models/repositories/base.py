# -*- coding: utf-8 -*-
"""Repository abstraction boundary.

Repositories return normalized dictionaries or explicit scalar results;
SQLAlchemy instances and sessions must never leak above this boundary
(SH-02 rule: no resolver or mutation imports a backend model directly).
"""
from __future__ import print_function

__author__ = "bibow"

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class EntityRepository(ABC):
    """Abstract base for per-entity repositories."""

    @property
    @abstractmethod
    def entity_type(self) -> str:
        ...

    @abstractmethod
    def get(self, **keys: Any) -> Optional[Dict[str, Any]]:
        """Return one normalized entity dict or None."""
        ...

    @abstractmethod
    def count(self, **keys: Any) -> int:
        """Return matching row count for existence checks."""
        ...

    @abstractmethod
    def list(self, info: Any, **filters: Any) -> Any:
        """Return the list/connection shape expected by GraphQL."""
        ...

    @abstractmethod
    def insert_update(self, info: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        """Create or update one entity and return a normalized dict."""
        ...

    @abstractmethod
    def delete(self, info: Any, **kwargs: Any) -> bool:
        """Delete one entity or return False for blocked-delete."""
        ...


__all__ = ["EntityRepository"]
