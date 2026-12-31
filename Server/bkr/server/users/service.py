# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

from bkr.server.configuration import service as configuration
from bkr.server.database import AnySession
from bkr.server.model import User


def get_root_password_validity(session: AnySession) -> int | None:
    """Return the number of days a root password is valid, or None if it never expires."""
    validity = configuration.get_current_value(session, "root_password_validity")
    return validity if isinstance(validity, int) else None


def get_root_password_expiry(session: AnySession, user: User) -> datetime | None:
    """Return the time when the user's root password expires, or None if it never does."""
    return user.root_password_expiry(get_root_password_validity(session))


def is_root_password_expired(session: AnySession, user: User) -> bool:
    """Return True if the user must change or clear the root password."""
    return user.is_root_password_expired(get_root_password_validity(session))
