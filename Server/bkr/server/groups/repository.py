# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import selectinload
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import ExcludedUserGroup, Group, User, UserGroup

_COLUMNS = {
    "id": Group.id,
    "group_name": Group.group_name,
    "display_name": Group.display_name,
    "created": Group.created,
}
_RELATED_COLUMNS = {
    "member.user_name": (Group.dyn_users, User.user_name),
    "member.display_name": (Group.dyn_users, User.display_name),
    "member.email_address": (Group.dyn_users, User.email_address),
    "owner.user_name": (Group.dyn_owners, User.user_name),
    "owner.display_name": (Group.dyn_owners, User.display_name),
    "owner.email_address": (Group.dyn_owners, User.email_address),
}


class GroupRepository(Repository[Group]):
    model = Group

    def get_by_name(self, name: str) -> Group | None:
        """Return the group with the given name, or None."""
        return self.session.scalars(select(Group).where(Group.group_name == name)).one_or_none()

    def list(self, query: ListQuery) -> Page[Group]:
        """Return one page of groups with their users and permissions."""
        return paginate(
            self.session,
            select(Group).options(
                selectinload(Group.user_group_assocs).joinedload(UserGroup.user),
                selectinload(Group.excluded_user_group_assocs).joinedload(ExcludedUserGroup.user),
                selectinload(Group.permissions),
            ),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Group.group_name],
            related_columns=_RELATED_COLUMNS,
        )
