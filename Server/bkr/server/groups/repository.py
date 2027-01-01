# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import Group


class GroupRepository(Repository[Group]):
    model = Group

    def get_by_name(self, name: str) -> Group | None:
        """Return the group with the given name, or None."""
        return self.session.scalars(select(Group).where(Group.group_name == name)).one_or_none()
