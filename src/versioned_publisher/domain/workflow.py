"""Draft -> Submitted -> Approved or Rejected. Every change locks its row and is audited."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import trail
from ..auth.rbac import NotAllowed, User, require
from ..db.models import Dataset, Version
from .versioning import supersede


class NotFound(LookupError):
    pass


class WorkflowError(RuntimeError):
    """The action does not fit the current state, or someone else got there first."""


def _lock(session: Session, version_id: int, revision: int) -> Version:
    """Lock the row, then check the caller saw its latest revision.

    The lock makes writers take turns. The revision check stops the second one from
    overwriting a change it never read.
    """
    version = session.get(Version, version_id, with_for_update=True, populate_existing=True)
    if version is None:
        raise NotFound(f"version {version_id} does not exist")
    if version.revision != revision:
        raise WorkflowError(f"version {version_id} has changed; reload it (now revision {version.revision})")
    return version


def _expect(version: Version, *states: str) -> None:
    if version.status not in states:
        raise WorkflowError(f"version {version.id} is {version.status}")


def create_dataset(session: Session, user: User, name: str) -> int:
    require(user, "create_dataset")
    with session.begin():
        if session.scalar(select(Dataset).where(Dataset.name == name)):
            raise WorkflowError(f"a dataset named {name!r} already exists")
        dataset = Dataset(name=name)
        session.add(dataset)
        session.flush()
        trail.record(session, user.name, "create dataset", dataset.id)
        return dataset.id


def create_draft(
    session: Session, user: User, dataset_id: int, payload: dict, valid_from: date, valid_until: date | None
) -> int:
    require(user, "edit")
    with session.begin():
        if session.get(Dataset, dataset_id) is None:
            raise NotFound(f"dataset {dataset_id} does not exist")
        version = Version(
            dataset_id=dataset_id, payload=payload, valid_from=valid_from,
            valid_until=valid_until, created_by=user.name,
        )
        session.add(version)
        session.flush()
        session.refresh(version)
        trail.record(session, user.name, "create draft", dataset_id, version)
        return version.id


def edit(session: Session, user: User, version_id: int, revision: int, payload: dict) -> int:
    require(user, "edit")
    with session.begin():
        version = _lock(session, version_id, revision)
        _expect(version, "draft", "rejected")
        before = trail.snapshot(version)
        version.payload = payload
        version.status = "draft"
        version.decided_by = None
        version.created_by = user.name  # the last author is who may not approve it
        version.revision += 1
        trail.record(session, user.name, "edit", version.dataset_id, version, before)
        return version.revision


def submit(session: Session, user: User, version_id: int, revision: int) -> int:
    require(user, "submit")
    with session.begin():
        version = _lock(session, version_id, revision)
        _expect(version, "draft")
        before = trail.snapshot(version)
        version.status = "submitted"
        version.revision += 1
        trail.record(session, user.name, "submit", version.dataset_id, version, before)
        return version.revision


def decide(session: Session, user: User, version_id: int, revision: int, approve: bool) -> int:
    require(user, "approve")
    with session.begin():
        dataset_id = session.scalar(select(Version.dataset_id).where(Version.id == version_id))
        if dataset_id is None:
            raise NotFound(f"version {version_id} does not exist")
        # One approval at a time per dataset, so two cannot both fit themselves around the same history.
        session.get(Dataset, dataset_id, with_for_update=True)
        version = _lock(session, version_id, revision)
        _expect(version, "submitted")
        if version.created_by == user.name:
            raise NotAllowed("you cannot decide your own change")
        if approve:
            _supersede_older(session, user, version)
        before = trail.snapshot(version)
        version.status = "approved" if approve else "rejected"
        version.decided_by = user.name
        version.revision += 1
        trail.record(session, user.name, "approve" if approve else "reject", dataset_id, version, before)
        return version.revision


def _supersede_older(session: Session, user: User, new: Version) -> None:
    query = (
        select(Version)
        .where(Version.dataset_id == new.dataset_id, Version.status == "approved")
        .where(Version.superseded_by.is_(None))
        .with_for_update()
    )
    approved = {v.id: v for v in session.scalars(query)}
    periods = [(v.id, v.valid_from, v.valid_until) for v in approved.values()]
    for version_id, action, last_day in supersede(new.valid_from, new.valid_until, periods):
        old = approved[version_id]
        before = trail.snapshot(old)
        if action == "close":
            old.valid_until = last_day
        else:
            old.superseded_by = new.id
        old.revision += 1
        trail.record(session, user.name, f"{action} superseded", new.dataset_id, old, before)
