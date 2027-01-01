# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Key

_COLUMNS = {"key_name": Key.key_name, "numeric": Key.numeric}


class KeyRepository(Repository[Key]):
    model = Key

    def get_by_name(self, key_name: str | None) -> Key | None:
        """Return the key type with the given name, or None."""
        return self.session.scalars(select(Key).where(Key.key_name == key_name)).one_or_none()

    def list(self, query: ListQuery) -> Page[Key]:
        """Return one page of key types."""
        return paginate(
            self.session,
            select(Key),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Key.key_name],
        )

    def list_searchable(self) -> Sequence[Key]:
        """Return the key types which are offered in the system search."""
        statement = select(Key).where(Key.key_name.not_in(Key.obsoleted_keys))
        return self.session.scalars(statement.order_by(Key.key_name)).all()
