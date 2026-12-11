# -*- coding: utf-8 -*-
"""Teaser repository (E-05)."""
from __future__ import print_function

from ..postgresql.teaser import TeaserModel
from ...types.teaser import TeaserListType, TeaserType
from .pg_base import PGEntityRepository


class TeaserPGRepository(PGEntityRepository):
    model_class = TeaserModel
    key_attribute = "teaser_uuid"
    type_class = TeaserType
    list_type_class = TeaserListType
    list_field_name = "teaser_list"
    entity_name = "teaser"
    LIST_FILTERS = ("site_uuid", "document_uuid", "locale", "status")


__all__ = ["TeaserPGRepository"]
