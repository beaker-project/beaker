# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import DistroTag

_COLUMNS = {"id": DistroTag.id, "tag": DistroTag.tag}


class DistroTagRepository(Repository[DistroTag]):
    model = DistroTag

    def get_or_create(self, tag: str) -> DistroTag:
        """Return the distro tag with the given name, and add it if it does not exist."""
        return DistroTag.lazy_create(tag=tag)

    def list(self, query: ListQuery) -> Page[DistroTag]:
        """Return one page of distro tags."""
        return paginate(
            self.session,
            select(DistroTag),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[DistroTag.tag],
        )
