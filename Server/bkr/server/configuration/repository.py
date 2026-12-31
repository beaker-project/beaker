# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import ConfigItem


def get_by_name(session: AnySession, name: str) -> ConfigItem | None:
    """Return the setting with the given name, or None."""
    return session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()
