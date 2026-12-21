"""HTTP endpoints."""

from datetime import UTC, date, datetime

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from ..audit import trail
from ..auth.entra import InvalidToken, TokenVerifier
from ..auth.rbac import NotAllowed, User, require
from ..db.models import Dataset, Version
from ..domain import workflow
from ..domain.versioning import PeriodError, business_date, record_state


class NewDataset(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class NewVersion(BaseModel):
    payload: dict
    valid_from: date
    valid_until: date | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("valid_until is before valid_from")
        return self


class Change(BaseModel):
    revision: int


class Edit(Change):
    payload: dict


ERRORS = {
    InvalidToken: 401,
    NotAllowed: 403,
    workflow.NotFound: 404,
    workflow.WorkflowError: 409,
    PeriodError: 409,
}


def create_app(engine: Engine, verifier: TokenVerifier, zone: str = "UTC") -> FastAPI:
    app = FastAPI(title="Versioned Data Publisher")
    bearer = HTTPBearer(auto_error=False)

    for error, status in ERRORS.items():
        def handler(request: Request, exc: Exception, status: int = status):
            return JSONResponse({"detail": str(exc)}, status_code=status)

        app.add_exception_handler(error, handler)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
        if credentials is None:
            raise InvalidToken("a bearer token is required")
        return verifier.verify(credentials.credentials)

    def session():
        with Session(engine) as s:
            yield s

    @app.post("/datasets", status_code=201)
    def create_dataset(body: NewDataset, user: User = Depends(current_user), s: Session = Depends(session)):
        return {"id": workflow.create_dataset(s, user, body.name)}

    @app.post("/datasets/{dataset_id}/versions", status_code=201)
    def create_version(
        dataset_id: int, body: NewVersion, user: User = Depends(current_user), s: Session = Depends(session)
    ):
        version_id = workflow.create_draft(s, user, dataset_id, body.payload, body.valid_from, body.valid_until)
        return {"id": version_id, "revision": 1}

    @app.put("/versions/{version_id}")
    def edit(version_id: int, body: Edit, user: User = Depends(current_user), s: Session = Depends(session)):
        return {"revision": workflow.edit(s, user, version_id, body.revision, body.payload)}

    @app.post("/versions/{version_id}/submit")
    def submit(version_id: int, body: Change, user: User = Depends(current_user), s: Session = Depends(session)):
        return {"revision": workflow.submit(s, user, version_id, body.revision)}

    @app.post("/versions/{version_id}/approve")
    def approve(version_id: int, body: Change, user: User = Depends(current_user), s: Session = Depends(session)):
        return {"revision": workflow.decide(s, user, version_id, body.revision, True)}

    @app.post("/versions/{version_id}/reject")
    def reject(version_id: int, body: Change, user: User = Depends(current_user), s: Session = Depends(session)):
        return {"revision": workflow.decide(s, user, version_id, body.revision, False)}

    @app.get("/datasets/{dataset_id}/versions")
    def versions(
        dataset_id: int, as_of: date | None = None,
        user: User = Depends(current_user), s: Session = Depends(session),
    ):
        require(user, "view")
        if s.get(Dataset, dataset_id) is None:
            raise workflow.NotFound(f"dataset {dataset_id} does not exist")
        today = as_of or business_date(datetime.now(UTC), zone)
        query = select(Version).where(Version.dataset_id == dataset_id).order_by(Version.id)
        return [
            {
                "id": v.id,
                **trail.snapshot(v),
                "state": record_state(v.valid_from, v.valid_until, v.superseded_by is not None, today)
                if v.status == "approved" else None,
            }
            for v in s.scalars(query)
        ]

    @app.get("/datasets/{dataset_id}/published")
    def published(
        dataset_id: int, as_of: date | None = None,
        user: User = Depends(current_user), s: Session = Depends(session),
    ):
        day = as_of or business_date(datetime.now(UTC), zone)
        return workflow.published_as_of(s, user, dataset_id, day)

    @app.get("/datasets/{dataset_id}/audit")
    def audit(dataset_id: int, user: User = Depends(current_user), s: Session = Depends(session)):
        require(user, "view")
        return [
            {"at": e.at.isoformat(), "actor": e.actor, "action": e.action,
             "version_id": e.version_id, "before": e.before, "after": e.after}
            for e in trail.history(s, dataset_id)
        ]

    return app
