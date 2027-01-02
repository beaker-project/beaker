# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import OSMajor, OSVersion


class OSVersionRepository(Repository[OSVersion]):
    model = OSVersion

    def get_for_update(self, id: int) -> OSVersion | None:
        """Return the OS version with its current arches, locked until the transaction ends, or None."""
        return (
            self.session.scalars(
                select(OSVersion)
                .where(OSVersion.id == id)
                .options(joinedload(OSVersion.arches))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            .unique()
            .one_or_none()
        )

    def get_or_create(self, osmajor: OSMajor, osminor: str) -> OSVersion:
        """Return the OS version for a change, and add it if it does not exist."""
        osversion = OSVersion.lazy_create(osmajor=osmajor, osminor=osminor)
        self.get_for_update(osversion.id)
        return osversion

    def list_all(self) -> list[OSVersion]:
        """Return all OS versions with their OS majors."""
        statement = (
            select(OSVersion).join(OSVersion.osmajor).options(contains_eager(OSVersion.osmajor))
        )
        return list(self.session.scalars(statement))
