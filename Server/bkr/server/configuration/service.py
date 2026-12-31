# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

from bkr.common.helpers import utcnow
from bkr.server.configuration import repository
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.model import ConfigItem, User

_MAX_INT = 2**31 - 1
_MAX_TEXT_BYTES = 2**16 - 1


def _get(session: AnySession, name: str) -> ConfigItem:
    item = repository.get_by_name(session, name)
    if item is None:
        raise NotFoundError("Setting %s does not exist" % name)
    return item


def _get_writable(session: AnySession, name: str) -> ConfigItem:
    item = _get(session, name)
    if item.readonly:
        raise InvalidError("Setting %s is read-only" % name)
    return item


def _check_value(item: ConfigItem, value: int | str | None) -> None:
    if value is None:
        return
    if item.numeric:
        if not isinstance(value, int) or abs(value) > _MAX_INT:
            raise InvalidError(
                "Value of %s must be an integer between %s and %s"
                % (item.name, -_MAX_INT, _MAX_INT)
            )
    elif not isinstance(value, str):
        raise InvalidError("Value of %s must be a string" % item.name)
    elif len(value.encode("utf8")) > _MAX_TEXT_BYTES:
        raise InvalidError("Value of %s must be at most %s bytes" % (item.name, _MAX_TEXT_BYTES))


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
    item = _get_writable(session, name)
    _check_value(item, value)
    if valid_from is not None and valid_from < utcnow():
        raise InvalidError("valid_from_at is in the past")
    new_value = item.value_class(item, value, user, valid_from)
    session.add(new_value)
    session.flush()
    return new_value.id


def delete_value(session: AnySession, name: str, value_id: int) -> None:
    """Delete a value which is not in effect yet."""
    item = _get_writable(session, name)
    value = repository.get_value(session, item, value_id)
    if value is None:
        raise NotFoundError("Setting %s has no value with id %s" % (name, value_id))
    if value.valid_from <= utcnow():
        raise InvalidError("Cannot delete a value of %s which is already in effect" % name)
    session.delete(value)
