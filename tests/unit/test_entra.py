from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from versioned_publisher.auth.entra import EntraVerifier, InvalidToken

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KEYS = SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=KEY.public_key()))
VERIFIER = EntraVerifier("tenant", "client", key_source=KEYS)


def token(key=KEY, **changes):
    claims = {
        "iss": "https://login.microsoftonline.com/tenant/v2.0",
        "aud": "client",
        "oid": "user-1",
        "roles": ["Analyst"],
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    return jwt.encode({**claims, **changes}, key, algorithm="RS256")


def test_a_good_token_gives_the_user_and_roles():
    user = VERIFIER.verify(token())
    assert (user.name, user.roles) == ("user-1", frozenset({"analyst"}))


@pytest.mark.parametrize(
    "bad",
    [
        token(aud="someone-else"),
        token(iss="https://login.microsoftonline.com/other/v2.0"),
        token(exp=datetime.now(UTC) - timedelta(minutes=1)),
        token(key=OTHER),
        "not-a-token",
    ],
)
def test_bad_tokens_are_refused(bad):
    with pytest.raises(InvalidToken):
        VERIFIER.verify(bad)
