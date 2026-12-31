# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

from bkr.server.configuration import repository
from bkr.server.core.errors import NotFoundError
from bkr.server.database import AnySession
from bkr.server.model import ConfigItem, User


def _get(session: AnySession, name: str) -> ConfigItem:
    item = repository.get_by_name(session, name)
    if item is None:
        raise NotFoundError("Setting %s does not exist" % name)
    return item


def get_current_value(
    session: AnySession, name: str, default: int | str | None = None
) -> int | str | None:
    """Return the value which is in effect now, or the default if it was never set."""
    return _get(session, name).current_value(default)


def set_value(
    session: AnySession,
    name: str,
    value: int | str | None,
    user: User,
    valid_from: datetime | None = None,
) -> int:
    """Set the value now or at the given time, and return the id of the new value."""
    new_value = _get(session, name).set_value(value, user, valid_from)
    session.add(new_value)
    session.flush()
    return new_value.id


def delete_value(session: AnySession, name: str, value_id: int) -> None:
    """Delete a value which is not in effect yet."""
    item = _get(session, name)
    value = repository.get_value(session, item, value_id)
    if value is None:
        raise NotFoundError("Setting %s has no value with id %s" % (name, value_id))
    item.remove_value(value)
    session.flush()
