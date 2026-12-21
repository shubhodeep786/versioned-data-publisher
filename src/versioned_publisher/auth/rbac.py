"""Who may do what."""

from dataclasses import dataclass

PERMISSIONS = {
    "view": {"analyst", "approver", "admin"},
    "create_dataset": {"admin"},
    "edit": {"analyst"},
    "submit": {"analyst"},
    "approve": {"approver"},
}


class NotAllowed(PermissionError):
    pass


@dataclass(frozen=True)
class User:
    name: str
    roles: frozenset[str]


def require(user: User, action: str) -> None:
    if not user.roles & PERMISSIONS[action]:
        raise NotAllowed(f"{user.name} may not {action.replace('_', ' ')}")
