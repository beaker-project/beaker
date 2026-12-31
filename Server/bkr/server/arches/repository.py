# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import Arch


class ArchRepository(Repository[Arch]):
    model = Arch

    def get_by_name(self, name: str) -> Arch | None:
        """Return the arch with the given name, or None."""
        return self.session.scalars(select(Arch).where(Arch.arch == name)).one_or_none()

    def list_all(self) -> list[Arch]:
        """Return all arches in order of their names."""
        return list(self.session.scalars(select(Arch).order_by(Arch.arch)))
