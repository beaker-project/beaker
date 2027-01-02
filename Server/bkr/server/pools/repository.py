# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import contains_eager, selectinload
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import (
    Group,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemPool,
    User,
)

_COLUMNS = {
    "id": SystemPool.id,
    "name": SystemPool.name,
    "owner.user_name": User.user_name,
    "owner.group_name": Group.group_name,
}


class SystemPoolRepository(Repository[SystemPool]):
    model = SystemPool

    def list(self, query: ListQuery) -> Page[SystemPool]:
        """Return one page of pools with their owners, systems and access policies."""
        rules = selectinload(SystemPool.access_policy).selectinload(SystemAccessPolicy.rules)
        systems = selectinload(SystemPool.systems)
        return paginate(
            self.session,
            select(SystemPool)
            .outerjoin(SystemPool.owning_user)
            .outerjoin(SystemPool.owning_group)
            .options(
                contains_eager(SystemPool.owning_user),
                contains_eager(SystemPool.owning_group),
                systems.selectinload(System.custom_access_policy),
                systems.selectinload(System.active_access_policy).selectinload(
                    SystemAccessPolicy.rules
                ),
                rules.joinedload(SystemAccessPolicyRule.user),
                rules.joinedload(SystemAccessPolicyRule.group),
            ),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[SystemPool.name],
        )
