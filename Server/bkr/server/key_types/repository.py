# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import Key


class KeyRepository(Repository[Key]):
    model = Key

    def get_by_name(self, key_name: str | None) -> Key | None:
        """Return the key type with the given name, or None."""
        return self.session.scalars(select(Key).where(Key.key_name == key_name)).one_or_none()
