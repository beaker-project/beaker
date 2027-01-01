# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Arch

_COLUMNS = {"id": Arch.id, "arch": Arch.arch}


class ArchRepository(Repository[Arch]):
    model = Arch

    def get_by_name(self, name: str) -> Arch | None:
        """Return the arch with the given name, or None."""
        return self.session.scalars(select(Arch).where(Arch.arch == name)).one_or_none()

    def list_all(self) -> Sequence[Arch]:
        """Return all arches in order of their names."""
        return self.session.scalars(select(Arch).order_by(Arch.arch)).all()

    def list(self, query: ListQuery) -> Page[Arch]:
        """Return one page of arches."""
        return paginate(
            self.session,
            select(Arch),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Arch.arch],
        )
