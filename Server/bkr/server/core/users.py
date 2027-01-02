# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server.core.schemas import UserResponse
from bkr.server.model import User


def to_user_response(user: User) -> UserResponse:
    """Return the public fields of the user as a response body."""
    return UserResponse(
        user_name=user.user_name,
        display_name=user.display_name,
        email_address=user.email_address,
        disabled=user.disabled,
        removed=user.removed and user.removed.replace(microsecond=0, tzinfo=UTC),
    )
