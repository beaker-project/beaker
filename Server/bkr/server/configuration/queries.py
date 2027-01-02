# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row, Select
from sqlalchemy.sql import select

from bkr.common.helpers import utcnow
from bkr.server.configuration.schemas import SettingListQuery, SettingValueListQuery
from bkr.server.core.errors import NotFoundError
from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.model import ConfigItem, User
from bkr.server.model.config import ConfigValueInt, ConfigValueString

type _ValueRow = Row[int, int | str | None, datetime, datetime, str]
type _ValueSelect = Select[int, int | str | None, datetime, datetime, str]

_COLUMNS = {
    "name": ConfigItem.name,
    "description": ConfigItem.description,
    "numeric": ConfigItem.numeric,
    "readonly": ConfigItem.readonly,
}


@dataclass(frozen=True)
class SettingValue:
    id: int
    value: int | str | None
    valid_from: datetime
    modified: datetime
    user: str


@dataclass(frozen=True)
class Setting:
    name: str
    description: str | None
    numeric: bool
    readonly: bool
    current_value: int | str | None
    next_value: SettingValue | None


def _to_setting(row: Row[ConfigItem]) -> Setting:
    (item,) = row
    next_value = item.next_value()
    return Setting(
        name=item.name,
        description=item.description,
        numeric=bool(item.numeric),
        readonly=bool(item.readonly),
        current_value=item.current_value(),
        next_value=SettingValue(
            next_value.id,
            next_value.value,
            next_value.valid_from,
            next_value.modified,
            next_value.user.user_name,
        )
        if next_value
        else None,
    )


def _to_value(row: _ValueRow) -> SettingValue:
    return SettingValue(*row)


def _select_values(
    session: AnySession, name: str
) -> tuple[type[ConfigValueInt] | type[ConfigValueString], _ValueSelect]:
    item = session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()
    if item is None:
        raise NotFoundError("Setting %s does not exist" % name)
    value_class = item.value_class
    statement = (
        select(
            value_class.id,
            value_class.value,
            value_class.valid_from,
            value_class.modified,
            User.user_name,
        )
        .join(value_class.user)
        .where(value_class.config_item_id == item.id)
    )
    return value_class, statement


def list_settings(session: AnySession, query: SettingListQuery) -> Page[Setting]:
    """Return one page of settings."""
    return paginate(
        session, select(ConfigItem), _COLUMNS, query, _to_setting, default_order=[ConfigItem.name]
    )


def get_setting(session: AnySession, name: str) -> Setting:
    """Return the setting with the given name."""
    row = session.execute(select(ConfigItem).where(ConfigItem.name == name)).one_or_none()
    if row is None:
        raise NotFoundError("Setting %s does not exist" % name)
    return _to_setting(row)


def list_values(session: AnySession, name: str, query: SettingValueListQuery) -> Page[SettingValue]:
    """Return one page of the values of a setting, the newest first."""
    value_class, statement = _select_values(session, name)
    columns = {
        "value": value_class.value,
        "valid_from_at": value_class.valid_from,
        "modified_at": value_class.modified,
    }
    return paginate(
        session,
        statement,
        columns,
        query,
        _to_value,
        default_order=[value_class.valid_from.desc(), value_class.id.desc()],
    )


def list_recent_values(session: AnySession, name: str, previous: int) -> list[SettingValue]:
    """Return the future values of a setting and this many of the previous ones."""
    value_class, statement = _select_values(session, name)
    statement = statement.order_by(value_class.valid_from.desc())
    now = utcnow()
    future = session.execute(statement.where(value_class.valid_from > now))
    past = session.execute(statement.where(value_class.valid_from <= now).limit(previous))
    return [_to_value(row) for row in (*future, *past)]


def get_value(session: AnySession, name: str, value_id: int) -> SettingValue:
    """Return one value of a setting."""
    value_class, statement = _select_values(session, name)
    row = session.execute(statement.where(value_class.id == value_id)).one_or_none()
    if row is None:
        raise NotFoundError("Setting %s has no value with id %s" % (name, value_id))
    return _to_value(row)
