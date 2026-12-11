# -*- coding: utf-8 -*-
"""CheckRun repository (E-06): integrity checks attached to manifests,
appended in the writer's transaction."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any

from sqlalchemy.orm import Session

from ..postgresql.check_run import CheckRunModel
from ...types.release import CheckRunListType, CheckRunType
from .pg_base import PGEntityRepository


class CheckRunPGRepository(PGEntityRepository):
    model_class = CheckRunModel
    key_attribute = "check_uuid"
    type_class = CheckRunType
    list_type_class = CheckRunListType
    list_field_name = "check_run_list"
    entity_name = "check_run"
    LIST_FILTERS = ("manifest_uuid", "check_type", "status")

    def append_check(
        self,
        session: Session,
        *,
        partition_key: str,
        manifest_uuid: str,
        site_uuid: str,
        check_type: str,
        status: str,
        result: dict,
        actor: dict,
    ) -> Any:
        now = datetime.datetime.now(datetime.timezone.utc)
        row = CheckRunModel(
            partition_key=partition_key,
            check_uuid=uuid4().hex,
            manifest_uuid=manifest_uuid,
            site_uuid=site_uuid,
            check_type=check_type,
            status=status,
            result=result,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["CheckRunPGRepository"]
