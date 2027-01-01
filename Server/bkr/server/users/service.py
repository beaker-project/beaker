# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

from bkr.server.configuration.repository import ConfigItemRepository
from bkr.server.database import AnySession
from bkr.server.model import User


def get_root_password_expiry(session: AnySession, user: User) -> datetime | None:
    """Return the time when the user's root password expires, or None if it never does."""
    return user.root_password_expiry(ConfigItemRepository(session).get_root_password_validity())


def is_root_password_expired(session: AnySession, user: User) -> bool:
    """Return True if the user must change or clear the root password."""
    validity_days = ConfigItemRepository(session).get_root_password_validity()
    return user.is_root_password_expired(validity_days)
