"""Two people acting at the same moment, on separate database connections."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from conftest import ANA, APPROVER, BEN, approved, draft
from sqlalchemy import select
from sqlalchemy.orm import Session

from versioned_publisher.db.models import Version
from versioned_publisher.domain import workflow


def race(engine, *actions) -> list[str]:
    """Run the actions together and say which succeeded."""
    start = Barrier(len(actions))

    def run(action):
        with Session(engine) as s:
            start.wait(timeout=10)
            try:
                action(s)
                return "ok"
            except workflow.WorkflowError:
                return "refused"

    with ThreadPoolExecutor(len(actions)) as pool:
        return sorted(pool.map(run, actions))


def test_two_edits_of_the_same_revision_cannot_both_succeed(engine, dataset):
    for year in range(2000, 2020):
        version = draft(engine, dataset, date(year, 1, 1), date(year, 12, 31))
        outcome = race(
            engine,
            lambda s, v=version: workflow.edit(s, ANA, v, 1, {"by": "ana"}),
            lambda s, v=version: workflow.edit(s, BEN, v, 1, {"by": "ben"}),
        )
        assert outcome == ["ok", "refused"]


def test_two_approvals_leave_one_version_in_force(engine, dataset):
    approved(engine, dataset, date(2026, 1, 1))
    pending = []
    for _ in range(2):
        version = draft(engine, dataset, date(2026, 6, 1))
        with Session(engine) as s:
            workflow.submit(s, ANA, version, 1)
        pending.append(version)
    race(engine, *(lambda s, v=v: workflow.decide(s, APPROVER, v, 2, True) for v in pending))
    with Session(engine) as s:
        open_ended = select(Version).where(
            Version.status == "approved", Version.superseded_by.is_(None), Version.valid_until.is_(None)
        )
        assert len(list(s.scalars(open_ended))) == 1
