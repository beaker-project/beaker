# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import Key


def get_by_name(session: AnySession, key_name: str | None) -> Key | None:
    """Return the key type with the given name, or None."""
    return session.scalars(select(Key).where(Key.key_name == key_name)).one_or_none()


def add(session: AnySession, key: Key) -> None:
    """Save a new key type."""
    session.add(key)
    session.flush()


def remove(session: AnySession, key: Key) -> None:
    """Delete the key type."""
    session.delete(key)
    session.flush()
