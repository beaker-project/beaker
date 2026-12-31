# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.repository import Repository
from bkr.server.model import DistroTag


class DistroTagRepository(Repository[DistroTag]):
    model = DistroTag

    def get_or_create(self, tag: str) -> DistroTag:
        """Return the distro tag with the given name, and add it if it does not exist."""
        return DistroTag.lazy_create(tag=tag)
