# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import OSMajor, OSVersion


def get_version(session: AnySession, id: int) -> OSVersion | None:
    """Return the OS version with the given id, or None."""
    return session.get(OSVersion, id)


def get_major(session: AnySession, name: str) -> OSMajor | None:
    """Return the OS major with the given name, or None."""
    return session.scalars(select(OSMajor).where(OSMajor.osmajor == name)).one_or_none()


def get_major_by_alias(session: AnySession, alias: str) -> OSMajor | None:
    """Return the OS major with the given alias, or None."""
    return session.scalars(select(OSMajor).where(OSMajor.alias == alias)).one_or_none()
