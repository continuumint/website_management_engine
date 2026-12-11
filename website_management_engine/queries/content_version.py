#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Content version reads (frozen contract:
contentDocumentVersionsByDocument)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.content import ContentVersionListType


def resolve_content_document_versions_by_document(
    info: Any, **kwargs: Dict[str, Any]
) -> ContentVersionListType:
    document_uuid = kwargs.get("document_uuid")
    return get_repo("content_version").list_for_document(
        info, document_uuid=document_uuid
    )


__all__ = ["resolve_content_document_versions_by_document"]
