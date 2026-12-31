# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Row
from sqlalchemy.sql import select

from bkr.server.core.errors import NotFoundError
from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    OSMajor,
    OSMajorInstallOptions,
    OSVersion,
)
from bkr.server.os_versions.schemas import OSVersionListQuery

type _VersionRow = Row[tuple[int, str | None, str | None, str | None]]

_COLUMNS = {
    "id": OSVersion.id,
    "osmajor": OSMajor.osmajor,
    "alias": OSMajor.alias,
    "osminor": OSVersion.osminor,
}
_SELECT = select(OSVersion.id, OSMajor.osmajor, OSMajor.alias, OSVersion.osminor).join(
    OSVersion.osmajor
)


@dataclass(frozen=True)
class OSVersionItem:
    id: int
    osmajor: str
    alias: str | None
    osminor: str | None
    arches: list[str]


@dataclass(frozen=True)
class OSMajorItem:
    osmajor: str
    alias: str | None
    arches: list[str]


@dataclass(frozen=True)
class InstallOptionsItem:
    arch: str | None
    ks_meta: str
    kernel_options: str
    kernel_options_post: str


def _to_items(session: AnySession, rows: Sequence[_VersionRow]) -> list[OSVersionItem]:
    arches = defaultdict(list)
    statement = (
        select(OSVersion.id, Arch.arch)
        .join(OSVersion.arches)
        .where(OSVersion.id.in_([row[0] for row in rows]))
        .order_by(Arch.arch)
    )
    for version_id, arch in session.execute(statement):
        arches[version_id].append(arch)
    return [
        OSVersionItem(id, osmajor or "", alias, osminor, arches[id])
        for id, osmajor, alias, osminor in rows
    ]


def list_os_versions(session: AnySession, query: OSVersionListQuery) -> Page[OSVersionItem]:
    """Return one page of OS versions."""
    page = paginate(
        session,
        _SELECT,
        _COLUMNS,
        query,
        lambda row: row,
        default_order=[OSMajor.osmajor, OSVersion.osminor, OSVersion.id],
    )
    return Page(_to_items(session, page.entries), page.count, page.page, page.page_size)


def get_os_version(session: AnySession, id: int) -> OSVersionItem:
    """Return the OS version with the given id."""
    items = _to_items(session, session.execute(_SELECT.where(OSVersion.id == id)).all())
    if not items:
        raise NotFoundError("OS version %s does not exist" % id)
    return items[0]


def get_os_major(session: AnySession, name: str) -> OSMajorItem:
    """Return the OS major with the arches of its distro trees."""
    row = session.execute(
        select(OSMajor.id, OSMajor.osmajor, OSMajor.alias).where(OSMajor.osmajor == name)
    ).one_or_none()
    if row is None:
        raise NotFoundError("OS major %s does not exist" % name)
    id, osmajor, alias = row
    arches = session.scalars(
        select(Arch.arch)
        .join(DistroTree, DistroTree.arch_id == Arch.id)
        .join(DistroTree.distro)
        .join(Distro.osversion)
        .where(OSVersion.osmajor_id == id)
        .distinct()
        .order_by(Arch.arch)
    )
    return OSMajorItem(osmajor or "", alias, [arch for arch in arches if arch is not None])


def list_install_options(session: AnySession, name: str) -> list[InstallOptionsItem]:
    """Return the install options of the OS major, for all arches first and then by arch."""
    osmajor_id = session.scalar(select(OSMajor.id).where(OSMajor.osmajor == name))
    if osmajor_id is None:
        raise NotFoundError("OS major %s does not exist" % name)
    rows = session.execute(
        select(
            Arch.arch,
            OSMajorInstallOptions.ks_meta,
            OSMajorInstallOptions.kernel_options,
            OSMajorInstallOptions.kernel_options_post,
        )
        .select_from(OSMajorInstallOptions)
        .outerjoin(OSMajorInstallOptions.arch)
        .where(OSMajorInstallOptions.osmajor_id == osmajor_id)
        .order_by(Arch.arch)
    )
    return [
        InstallOptionsItem(arch, ks_meta or "", kernel_options or "", kernel_options_post or "")
        for arch, ks_meta, kernel_options, kernel_options_post in rows
    ]
