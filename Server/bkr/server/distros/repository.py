# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import joinedload
from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import Distro, OSVersion


class DistroRepository(Repository[Distro]):
    model = Distro

    def get_by_name(self, name: str) -> Distro | None:
        """Return the distro with the given name, or None."""
        return self.session.scalars(select(Distro).where(Distro.name == name)).one_or_none()

    def get_for_update(self, id: int) -> Distro | None:
        """Return the distro with its current tags, locked until the transaction ends, or None."""
        return (
            self.session.scalars(
                select(Distro)
                .where(Distro.id == id)
                .options(joinedload(Distro._tags))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .unique()
            .one_or_none()
        )

    def get_or_create(self, name: str, osversion: OSVersion) -> Distro:
        """Return the distro with the given name for a change, and add it if it does not exist."""
        distro = Distro.lazy_create(name=name, osversion=osversion)
        self.get_for_update(distro.id)
        return distro
