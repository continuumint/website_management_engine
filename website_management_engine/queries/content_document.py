#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Content document reads (frozen contract: contentDocument,
contentDocumentList)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.content import (
    ContentDocumentListType,
    ContentDocumentType,
)


def resolve_content_document(info: Any, **kwargs: Dict[str, Any]):
    document_uuid = kwargs.get("document_uuid")
    if not document_uuid:
        return None
    return get_repo("content_document").resolve_single(
        info, document_uuid=str(document_uuid)
    )


def resolve_content_document_list(
    info: Any, **kwargs: Dict[str, Any]
) -> ContentDocumentListType:
    return get_repo("content_document").list(info, **kwargs)


__all__ = ["resolve_content_document", "resolve_content_document_list"]
