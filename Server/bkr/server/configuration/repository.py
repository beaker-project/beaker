# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.database import AnySession
from bkr.server.model import ConfigItem
from bkr.server.model.config import ConfigValueInt, ConfigValueString


def get_by_name(session: AnySession, name: str) -> ConfigItem | None:
    """Return the setting with the given name, or None."""
    return session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()


def get_value(
    session: AnySession, item: ConfigItem, value_id: int
) -> ConfigValueInt | ConfigValueString | None:
    """Return the value of the setting with the given id, or None."""
    value = session.get(item.value_class, value_id)
    return value if value is not None and value.config_item_id == item.id else None
