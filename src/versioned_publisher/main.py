"""Production entry point: `uvicorn --factory versioned_publisher.main:app`."""

import os

from sqlalchemy import create_engine

from .api.datasets import create_app
from .auth.entra import EntraVerifier


def app():
    verifier = EntraVerifier(os.environ["ENTRA_TENANT_ID"], os.environ["ENTRA_CLIENT_ID"])
    return create_app(create_engine(os.environ["DATABASE_URL"]), verifier, os.environ.get("BUSINESS_TIMEZONE", "UTC"))
