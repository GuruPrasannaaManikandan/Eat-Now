"""
Authentication seam.

`get_current_user` is the ONLY place that decides who is calling. Today it has a
DEV-ONLY mock that trusts three headers. That is fine on a laptop and is refused when
ENVIRONMENT=production. When the Auth teammate's module is ready, replace the body of
`get_current_user` with their token verification (keep the CurrentUser it returns).
"""
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from app.core.config import get_settings
from app.core.errors import AuthNotIntegratedError, ForbiddenError, UnauthorizedError
from app.models.enums import Role


@dataclass(frozen=True)
class CurrentUser:
    id: int
    role: Role
    canteen_id: int | None = None  # set for staff: the canteen they work at


def get_current_user(
    x_dev_user_id: Annotated[int | None, Header()] = None,
    x_dev_role: Annotated[str | None, Header()] = None,
    x_dev_canteen_id: Annotated[int | None, Header()] = None,
) -> CurrentUser:
    if get_settings().auth_mode != "dev":
        raise AuthNotIntegratedError()
    if x_dev_user_id is None or x_dev_role not in (Role.STUDENT.value, Role.STAFF.value):
        raise UnauthorizedError("Dev auth needs X-Dev-User-Id and X-Dev-Role (student|staff) headers.")
    return CurrentUser(id=x_dev_user_id, role=Role(x_dev_role), canteen_id=x_dev_canteen_id)


def require_student(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
    if user.role != Role.STUDENT:
        raise ForbiddenError("Only students can use this endpoint.")
    return user


def require_staff(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
    if user.role != Role.STAFF or user.canteen_id is None:
        raise ForbiddenError("Only canteen staff can use this endpoint.")
    return user
