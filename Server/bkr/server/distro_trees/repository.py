# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import contains_eager
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Arch, Distro, DistroTag, DistroTree, OSMajor, OSVersion

_COLUMNS = {
    "id": DistroTree.id,
    "distro": Distro.name,
    "variant": DistroTree.variant,
    "arch": Arch.arch,
    "osmajor": OSMajor.osmajor,
    "osminor": OSVersion.osminor,
    "created_at": DistroTree.date_created,
}


class DistroTreeRepository(Repository[DistroTree]):
    model = DistroTree

    def list(self, query: ListQuery) -> Page[DistroTree]:
        """Return one page of the distro trees which are in a lab, newest first."""
        distro = contains_eager(DistroTree.distro)
        return paginate(
            self.session,
            select(DistroTree)
            .join(DistroTree.distro)
            .join(Distro.osversion)
            .join(OSVersion.osmajor)
            .join(DistroTree.arch)
            .where(DistroTree.lab_controller_assocs.any())
            .options(
                distro.contains_eager(Distro.osversion).contains_eager(OSVersion.osmajor),
                distro.selectinload(Distro._tags),
                contains_eager(DistroTree.arch),
            ),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[DistroTree.date_created.desc(), DistroTree.id.desc()],
            related_columns={"tags": (Distro._tags, DistroTag.tag)},
            partial_columns=[Distro.name],
        )
