# -*- coding: utf-8 -*-
"""DeploymentTarget repository (E-06): authorized account/target
mappings. Provisioning writes go through the generic guarded
``insert_update``; release and deploy flows only read/authorize here."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Optional

from ..postgresql.deployment_target import DeploymentTargetModel
from ...types.release import DeploymentTargetListType, DeploymentTargetType
from ...utils.errors import TENANT_SCOPE_INVALID, EngineError
from .pg_base import PGEntityRepository


class DeploymentTargetPGRepository(PGEntityRepository):
    model_class = DeploymentTargetModel
    key_attribute = "target_uuid"
    type_class = DeploymentTargetType
    list_type_class = DeploymentTargetListType
    list_field_name = "deployment_target_list"
    entity_name = "deployment_target"
    LIST_FILTERS = ("site_uuid", "provider", "status")

    def require_authorized(
        self, partition_key: str, target_uuid: str
    ) -> Any:
        """The manifest-frozen target binding: a missing target is a
        tenant-scope fault; anything but ``authorized`` fails closed."""
        row = self._get_row(partition_key, target_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"deployment target {target_uuid!r} does not exist in "
                "this tenant partition",
            )
        if row.status != "authorized":
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"deployment target {target_uuid!r} is not authorized "
                f"(status {row.status})",
                {"target_uuid": target_uuid, "status": row.status},
            )
        return row


__all__ = ["DeploymentTargetPGRepository"]
