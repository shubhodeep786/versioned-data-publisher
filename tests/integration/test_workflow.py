from datetime import date

import pytest
from conftest import ADMIN, ANA, APPROVER, ROOT, approved, draft, person
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from versioned_publisher.api.datasets import create_app
from versioned_publisher.auth.entra import InvalidToken
from versioned_publisher.auth.rbac import NotAllowed
from versioned_publisher.db.models import AuditEvent, Base, Version
from versioned_publisher.domain import workflow
from versioned_publisher.domain.versioning import PeriodError

USERS = {"admin": ADMIN, "ana": ANA, "app": APPROVER, "nobody": person("x", "none")}


class FakeVerifier:
    def verify(self, token):
        if token not in USERS:
            raise InvalidToken("unknown token")
        return USERS[token]


def as_user(name):
    return {"Authorization": f"Bearer {name}"}


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine, FakeVerifier()))


def test_models_match_the_migration(engine):
    database = inspect(engine)
    assert set(database.get_table_names()) - {"flyway_schema_history"} == set(Base.metadata.tables)
    for name, table in Base.metadata.tables.items():
        found = {c["name"]: (str(c["type"].compile(engine.dialect)), c["nullable"]) for c in database.get_columns(name)}
        expected = {c.name: (str(c.type.compile(engine.dialect)), c.nullable) for c in table.columns}
        assert found == expected, name


def test_publishing_through_the_api(client):
    dataset = client.post("/datasets", json={"name": "fx"}, headers=as_user("admin")).json()["id"]
    body = {"payload": {"rate": 1}, "valid_from": "2026-01-01"}
    version = client.post(f"/datasets/{dataset}/versions", json=body, headers=as_user("ana")).json()["id"]
    client.post(f"/versions/{version}/submit", json={"revision": 1}, headers=as_user("ana"))
    assert client.post(f"/versions/{version}/approve", json={"revision": 2}, headers=as_user("app")).status_code == 200

    rows = client.get(f"/datasets/{dataset}/versions?as_of=2026-02-01", headers=as_user("ana")).json()
    assert [(r["status"], r["state"]) for r in rows] == [("approved", "Live")]
    actions = [e["action"] for e in client.get(f"/datasets/{dataset}/audit", headers=as_user("app")).json()]
    assert actions == ["create dataset", "create draft", "submit", "approve"]


@pytest.mark.parametrize(
    "who,method,path,body",
    [
        ("ana", "post", "/datasets", {"name": "n"}),
        ("app", "post", "/datasets", {"name": "n"}),
        ("admin", "post", "/datasets/{d}/versions", {"payload": {}, "valid_from": "2026-01-01"}),
        ("app", "put", "/versions/{v}", {"revision": 1, "payload": {}}),
        ("admin", "post", "/versions/{v}/submit", {"revision": 1}),
        ("ana", "post", "/versions/{v}/approve", {"revision": 1}),
        ("admin", "post", "/versions/{v}/reject", {"revision": 1}),
        ("nobody", "get", "/datasets/{d}/versions", None),
        ("nobody", "get", "/datasets/{d}/audit", None),
    ],
)
def test_each_role_is_refused_what_it_may_not_do(client, engine, dataset, who, method, path, body):
    version = draft(engine, dataset, date(2026, 1, 1))
    url = path.format(d=dataset, v=version)
    response = client.request(method.upper(), url, json=body, headers=as_user(who))
    assert response.status_code == 403


@pytest.mark.parametrize("headers", [{}, as_user("forged")])
def test_a_missing_or_unknown_token_is_401(client, dataset, headers):
    assert client.get(f"/datasets/{dataset}/versions", headers=headers).status_code == 401


def test_you_cannot_approve_your_own_change(engine, dataset):
    both = person("sam", "analyst")
    version = draft(engine, dataset, date(2026, 1, 1), user=both)
    with Session(engine) as s:
        workflow.submit(s, both, version, 1)
    with Session(engine) as s, pytest.raises(NotAllowed, match="your own"):
        workflow.decide(s, person("sam", "approver"), version, 2, True)


def test_a_newer_version_closes_the_older_one(engine, dataset):
    first = approved(engine, dataset, date(2026, 1, 1))
    second = approved(engine, dataset, date(2026, 4, 1))
    with Session(engine) as s:
        assert s.get(Version, first).valid_until == date(2026, 3, 31)
        assert s.get(Version, second).valid_until is None


def test_a_rejected_version_can_be_edited_and_resubmitted(engine, dataset):
    version = draft(engine, dataset, date(2026, 1, 1))
    with Session(engine) as s:
        workflow.submit(s, ANA, version, 1)
    with Session(engine) as s:
        workflow.decide(s, APPROVER, version, 2, False)
    with Session(engine) as s:
        assert workflow.edit(s, ANA, version, 3, {"fixed": True}) == 4
    with Session(engine) as s:
        workflow.submit(s, ANA, version, 4)


def test_a_change_is_undone_if_its_audit_event_cannot_be_written(engine, dataset, monkeypatch):
    version = draft(engine, dataset, date(2026, 1, 1))

    def fail(*args, **kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr(workflow.trail, "record", fail)
    with Session(engine) as s, pytest.raises(RuntimeError):
        workflow.submit(s, ANA, version, 1)
    with Session(engine) as s:
        assert s.get(Version, version).status == "draft"


@pytest.mark.parametrize("statement", ["UPDATE audit_events SET actor = 'x'", "DELETE FROM audit_events"])
def test_audit_cannot_be_rewritten(engine, dataset, statement):
    with engine.connect() as conn, pytest.raises(DBAPIError, match="append-only"):
        conn.execute(text(statement))


def test_the_app_role_can_add_audit_events_but_not_change_them(engine, dataset):
    with engine.begin() as conn:
        conn.exec_driver_sql((ROOT / "sql" / "governance" / "app_role.sql").read_text().replace("%", "%%"))
    for statement in ["UPDATE audit_events SET actor = 'x'", "DELETE FROM audit_events"]:
        with engine.connect() as conn:
            conn.execute(text("SET ROLE publisher_app"))
            with pytest.raises(DBAPIError, match="permission denied"):
                conn.execute(text(statement))
            conn.rollback()
    engine.dispose()  # do not hand a connection with a changed role back to the pool
    with Session(engine) as s:
        s.execute(text("SET ROLE publisher_app"))
        s.commit()
        assert workflow.create_dataset(s, ADMIN, "second")
        assert len(list(s.scalars(select(AuditEvent)))) == 2


def test_a_covered_version_is_retired_and_history_answers_by_date(client, engine, dataset):
    first = approved(engine, dataset, date(2026, 1, 1))
    second = approved(engine, dataset, date(2026, 4, 1))
    third = approved(engine, dataset, date(2026, 4, 1))
    with Session(engine) as s:
        assert s.get(Version, second).superseded_by == third
    url = f"/datasets/{dataset}/published?as_of="
    on = {d: [r["version_id"] for r in client.get(url + d, headers=as_user("ana")).json()]
          for d in ("2025-12-31", "2026-03-31", "2026-04-01")}
    assert on == {"2025-12-31": [], "2026-03-31": [first], "2026-04-01": [third]}


@pytest.mark.parametrize("start", [date(2026, 1, 1), date(2026, 3, 15)])
def test_an_approval_that_would_lose_the_tail_changes_nothing(engine, dataset, start):
    old = approved(engine, dataset, start)
    new = draft(engine, dataset, date(2026, 3, 1), date(2026, 3, 31))
    with Session(engine) as s:
        workflow.submit(s, ANA, new, 1)
    with Session(engine) as s, pytest.raises(PeriodError, match="continues past"):
        workflow.decide(s, APPROVER, new, 2, True)
    with Session(engine) as s:
        assert (s.get(Version, new).status, s.get(Version, old).revision) == ("submitted", 3)


def test_the_database_refuses_self_approval_without_the_application(engine, dataset):
    version = draft(engine, dataset, date(2026, 1, 1))
    with Session(engine) as s:
        workflow.submit(s, ANA, version, 1)
    with engine.connect() as conn, pytest.raises(DBAPIError, match="your own change"):
        conn.execute(text("SELECT decide_version(:v, 2, 'ana', true)"), {"v": version})
