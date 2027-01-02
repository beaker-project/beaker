# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import User

_COLUMNS = {
    "id": User.id,
    "user_name": User.user_name,
    "display_name": User.display_name,
    "email_address": User.email_address,
    "disabled": User.disabled,
    "removed": User.removed,
}


class UserRepository(Repository[User]):
    model = User

    def list(self, query: ListQuery) -> Page[User]:
        """Return one page of users."""
        return paginate(
            self.session,
            select(User),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[User.user_name, User.user_id],
        )
