"""A private schema per test, built by the real migration, in the database at TEST_DATABASE_URL."""

import os
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from versioned_publisher.auth.rbac import User
from versioned_publisher.domain import workflow
from versioned_publisher.migrate import migrate

ROOT = Path(__file__).parents[1]
URL = os.environ.get("TEST_DATABASE_URL")


def person(name: str, role: str) -> User:
    return User(name, frozenset({role}))


ADMIN, ANA, BEN, APPROVER = (
    person("admin", "admin"), person("ana", "analyst"), person("ben", "analyst"), person("app", "approver")
)


@pytest.fixture
def engine():
    if not URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    owner = create_engine(URL)
    with owner.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS publisher_test CASCADE"))
    engine = create_engine(URL, connect_args={"options": "-csearch_path=publisher_test"})
    migrate(URL, schema="publisher_test")
    yield engine
    engine.dispose()
    with owner.begin() as conn:
        conn.execute(text("DROP SCHEMA publisher_test CASCADE"))
    owner.dispose()


def draft(engine, dataset_id, start: date, end: date | None = None, user: User = ANA) -> int:
    with Session(engine) as s:
        return workflow.create_draft(s, user, dataset_id, {"v": start.isoformat()}, start, end)


def approved(engine, dataset_id, start: date, end: date | None = None) -> int:
    version_id = draft(engine, dataset_id, start, end)
    with Session(engine) as s:
        workflow.submit(s, ANA, version_id, 1)
    with Session(engine) as s:
        workflow.decide(s, APPROVER, version_id, 2, True)
    return version_id


@pytest.fixture
def dataset(engine) -> int:
    with Session(engine) as s:
        return workflow.create_dataset(s, ADMIN, "rates")
