# -*- coding: utf-8 -*-
"""WebhookReceipt repository (E-06): append-only raw receipts of signed
provider callbacks, written inside the caller's transaction."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from sqlalchemy.orm import Session
from uuid import uuid4
from typing import Any

from ..postgresql.webhook_receipt import WebhookReceiptModel
from ...types.release import WebhookReceiptListType, WebhookReceiptType
from ...utils.crypto import content_hash
from .pg_base import PGEntityRepository


class WebhookReceiptPGRepository(PGEntityRepository):
    model_class = WebhookReceiptModel
    key_attribute = "receipt_uuid"
    type_class = WebhookReceiptType
    list_type_class = WebhookReceiptListType
    list_field_name = "webhook_receipt_list"
    entity_name = "webhook_receipt"
    LIST_FILTERS = ("deploy_run_uuid", "source", "verified")

    def append_receipt(
        self,
        session: Session,
        *,
        partition_key: str,
        deploy_run_uuid: str,
        source: str,
        payload: dict,
        signature: str,
        verified: bool,
        actor: dict,
    ) -> Any:
        assert verified, "an unsigned callback is never recorded as received"
        now = datetime.datetime.now(datetime.timezone.utc)
        row = WebhookReceiptModel(
            partition_key=partition_key,
            receipt_uuid=uuid4().hex,
            deploy_run_uuid=deploy_run_uuid,
            source=source,
            payload_hash=content_hash(payload),
            signature=str(signature),
            verified=verified,
            payload=payload,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["WebhookReceiptPGRepository"]
