# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row
from sqlalchemy.sql import select

from bkr.server.core.errors import NotFoundError
from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.distros.schemas import DistroListQuery
from bkr.server.model import Arch, Distro, DistroTag, DistroTree, LabController, OSMajor, OSVersion
from bkr.server.model.distrolibrary import LabControllerDistroTree

type _DistroRow = Row[tuple[int, str, str | None, str | None, datetime]]

_COLUMNS = {
    "id": Distro.id,
    "name": Distro.name,
    "osmajor": OSMajor.osmajor,
    "osminor": OSVersion.osminor,
    "created_at": Distro.date_created,
}
_SELECT = (
    select(Distro.id, Distro.name, OSMajor.osmajor, OSVersion.osminor, Distro.date_created)
    .join(Distro.osversion)
    .join(OSVersion.osmajor)
)


@dataclass(frozen=True)
class DistroItem:
    id: int
    name: str
    osmajor: str
    osminor: str | None
    created: datetime
    tags: list[str]


@dataclass(frozen=True)
class TreeOfDistro:
    id: int
    variant: str | None
    arch: str
    lab_controllers: list[str]


def _to_items(session: AnySession, rows: Sequence[_DistroRow]) -> list[DistroItem]:
    tags = defaultdict(list)
    statement = (
        select(Distro.id, DistroTag.tag)
        .join(Distro._tags)
        .where(Distro.id.in_([row[0] for row in rows]))
    )
    for distro_id, tag in session.execute(statement):
        tags[distro_id].append(tag)
    return [
        DistroItem(id, name, osmajor or "", osminor, created, sorted(tags[id]))
        for id, name, osmajor, osminor, created in rows
    ]


def list_distros(session: AnySession, query: DistroListQuery) -> Page[DistroItem]:
    """Return one page of the distros which are in a lab, newest first."""
    statement = _SELECT.where(Distro.trees.any(DistroTree.lab_controller_assocs.any()))
    page = paginate(
        session,
        statement,
        _COLUMNS,
        query,
        lambda row: row,
        default_order=[Distro.date_created.desc(), Distro.id.desc()],
        related_columns={"tags": (Distro._tags, DistroTag.tag)},
        partial_columns=[Distro.name],
    )
    return Page(_to_items(session, page.entries), page.count, page.page, page.page_size)


def get_distro(session: AnySession, id: int) -> DistroItem:
    """Return the distro with the given id."""
    items = _to_items(session, session.execute(_SELECT.where(Distro.id == id)).all())
    if not items:
        raise NotFoundError("No such distro %s" % id)
    return items[0]


def list_trees(session: AnySession, distro_id: int) -> list[TreeOfDistro]:
    """Return the trees of the distro with the lab controllers which have them."""
    lab_controllers = defaultdict(set)
    statement = (
        select(LabControllerDistroTree.distro_tree_id, LabController.fqdn)
        .join(LabControllerDistroTree.lab_controller)
        .join(LabControllerDistroTree.distro_tree)
        .where(DistroTree.distro_id == distro_id)
    )
    for tree_id, fqdn in session.execute(statement):
        lab_controllers[tree_id].add(fqdn)
    rows = session.execute(
        select(DistroTree.id, DistroTree.variant, Arch.arch)
        .join(DistroTree.arch)
        .where(DistroTree.distro_id == distro_id)
        .order_by(DistroTree.variant, DistroTree.arch_id)
    )
    return [
        TreeOfDistro(id, variant, arch or "", sorted(lab_controllers[id]))
        for id, variant, arch in rows
    ]
