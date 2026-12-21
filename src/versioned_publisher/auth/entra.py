"""Token verification. The API takes any TokenVerifier, so tests need no Microsoft account."""

from typing import Protocol

import jwt

from .rbac import User


class InvalidToken(ValueError):
    pass


class TokenVerifier(Protocol):
    def verify(self, token: str) -> User: ...


class EntraVerifier:
    """Verify a Microsoft Entra ID access token. App roles arrive in the "roles" claim."""

    def __init__(self, tenant_id: str, audience: str, key_source=None):
        if not tenant_id or not audience:
            raise ValueError("tenant id and audience are required")
        base = f"https://login.microsoftonline.com/{tenant_id}"
        self._issuer = f"{base}/v2.0"
        self._audience = audience
        self._keys = key_source or jwt.PyJWKClient(f"{base}/discovery/v2.0/keys")

    def verify(self, token: str) -> User:
        try:
            key = self._keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "iss", "aud", "oid"]},
            )
        except jwt.PyJWTError as error:
            raise InvalidToken("the token was not accepted") from error
        roles = frozenset(role.lower() for role in claims.get("roles", []))
        return User(claims["oid"], roles)  # oid never changes; names and emails can
