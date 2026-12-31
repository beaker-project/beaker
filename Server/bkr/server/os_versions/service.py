# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING

from bkr.server.arches.repository import ArchRepository
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.model import Arch, OSMajor
from bkr.server.os_majors.repository import OSMajorRepository
from bkr.server.os_versions.repository import OSVersionRepository
from bkr.server.os_versions.schemas import (
    InstallOptionsEntry,
    ReplaceInstallOptionsRequest,
    UpdateOSMajorRequest,
    UpdateOSVersionRequest,
)


def _get_major(session: AnySession, name: str) -> OSMajor:
    osmajor = OSMajorRepository(session).get_by_name(name)
    if osmajor is None:
        raise NotFoundError("OS major %s does not exist" % name)
    return osmajor


def _get_arch(session: AnySession, name: str) -> Arch:
    arch = ArchRepository(session).get_by_name(name)
    if arch is None:
        raise InvalidError("No such arch %r" % name)
    return arch


def update_version(session: AnySession, id: int, changes: UpdateOSVersionRequest) -> None:
    """Change the arches of an OS version."""
    osversion = OSVersionRepository(session).get_for_update(id)
    if osversion is None:
        raise NotFoundError("OS version %s does not exist" % id)
    if changes.arches is not MISSING:
        osversion.set_arches({_get_arch(session, name) for name in changes.arches or []})
    session.flush()


def update_major(session: AnySession, name: str, changes: UpdateOSMajorRequest) -> None:
    """Change the alias of an OS major."""
    osmajor = _get_major(session, name)
    if changes.alias is not MISSING:
        if changes.alias:
            _require_unused_alias(session, osmajor, changes.alias)
        osmajor.set_alias(changes.alias or None)
    session.flush()


def _require_unused_alias(session: AnySession, osmajor: OSMajor, alias: str) -> None:
    existing = OSMajorRepository(session).get_by_name(alias)
    if existing is None:
        existing = OSMajorRepository(session).get_by_alias(alias)
        if existing is osmajor:
            return
    if existing is not None:
        raise InvalidError(
            "Cannot save alias %s, it is already used by %s" % (alias, existing.osmajor)
        )


def replace_install_options(
    session: AnySession, name: str, new: ReplaceInstallOptionsRequest
) -> None:
    """Replace the install options of an OS major for all arches."""
    osmajor = _get_major(session, name)
    entries: dict[Arch | None, InstallOptionsEntry] = {}
    for entry in new.entries:
        arch = None if entry.arch is None else _get_arch(session, entry.arch)
        if arch in entries:
            raise InvalidError("More than one entry for arch %s" % entry.arch)
        entries[arch] = entry
    for arch in set(osmajor.install_options_by_arch) - set(entries):
        osmajor.remove_install_options(arch)
    for arch, entry in entries.items():
        osmajor.set_install_options(
            arch,
            ks_meta=entry.ks_meta or "",
            kernel_options=entry.kernel_options or "",
            kernel_options_post=entry.kernel_options_post or "",
        )
    session.flush()
