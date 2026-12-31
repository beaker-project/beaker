# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import OSMajor


class OSMajorRepository(Repository[OSMajor]):
    model = OSMajor

    def get_by_name(self, name: str) -> OSMajor | None:
        """Return the OS major with the given name, or None."""
        return self.session.scalars(select(OSMajor).where(OSMajor.osmajor == name)).one_or_none()

    def get_by_alias(self, alias: str) -> OSMajor | None:
        """Return the OS major with the given alias, or None."""
        return self.session.scalars(select(OSMajor).where(OSMajor.alias == alias)).one_or_none()
