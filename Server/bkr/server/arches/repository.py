# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import Arch


def get_by_name(session: AnySession, name: str) -> Arch | None:
    """Return the arch with the given name, or None."""
    return session.scalars(select(Arch).where(Arch.arch == name)).one_or_none()


def list_all(session: AnySession) -> list[Arch]:
    """Return all arches in order of their names."""
    return list(session.scalars(select(Arch).order_by(Arch.arch)))
