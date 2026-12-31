# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass

from sqlalchemy import Row
from sqlalchemy.sql import select

from bkr.server.core.errors import NotFoundError
from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.key_types.schemas import KeyTypeListQuery
from bkr.server.model import Key

_COLUMNS = {"key_name": Key.key_name, "numeric": Key.numeric}
_SELECT = select(Key.key_name, Key.numeric)


@dataclass(frozen=True)
class KeyTypeItem:
    key_name: str
    numeric: bool


def _to_item(row: Row[tuple[str, bool | None]]) -> KeyTypeItem:
    key_name, numeric = row
    return KeyTypeItem(key_name, bool(numeric))


def list_key_types(session: AnySession, query: KeyTypeListQuery) -> Page[KeyTypeItem]:
    """Return one page of key types."""
    return paginate(session, _SELECT, _COLUMNS, query, _to_item, default_order=[Key.key_name])


def list_searchable_key_types(session: AnySession) -> list[KeyTypeItem]:
    """Return the key types which are offered in the system search."""
    statement = _SELECT.where(Key.key_name.not_in(Key.obsoleted_keys)).order_by(Key.key_name)
    return [_to_item(row) for row in session.execute(statement)]


def get_key_type(session: AnySession, key_name: str) -> KeyTypeItem:
    """Return the key type with the given name."""
    row = session.execute(_SELECT.where(Key.key_name == key_name)).one_or_none()
    if row is None:
        raise NotFoundError("Key type %s does not exist" % key_name)
    return _to_item(row)
