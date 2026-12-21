"""Audit events are added to the caller's transaction, so a change and its record commit together."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import AuditEvent, Version


def snapshot(version: Version) -> dict:
    return {
        "payload": version.payload,
        "valid_from": version.valid_from.isoformat(),
        "valid_until": version.valid_until.isoformat() if version.valid_until else None,
        "status": version.status,
        "revision": version.revision,
        "superseded_by": version.superseded_by,
    }


def record(session: Session, actor: str, action: str, dataset_id: int, version=None, before=None) -> None:
    session.add(
        AuditEvent(
            actor=actor,
            action=action,
            dataset_id=dataset_id,
            version_id=version.id if version else None,
            before=before,
            after=snapshot(version) if version else None,
        )
    )


def history(session: Session, dataset_id: int) -> list[AuditEvent]:
    query = select(AuditEvent).where(AuditEvent.dataset_id == dataset_id).order_by(AuditEvent.id)
    return list(session.scalars(query))
