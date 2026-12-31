# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING

from bkr.server.arches import repository as arches
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.model import Arch, OSMajor
from bkr.server.os_versions import repository
from bkr.server.os_versions.schemas import (
    InstallOptionsEntry,
    ReplaceInstallOptionsRequest,
    UpdateOSMajorRequest,
    UpdateOSVersionRequest,
)


def _get_major(session: AnySession, name: str) -> OSMajor:
    osmajor = repository.get_major(session, name)
    if osmajor is None:
        raise NotFoundError("OS major %s does not exist" % name)
    return osmajor


def _get_arch(session: AnySession, name: str) -> Arch:
    arch = arches.get_by_name(session, name)
    if arch is None:
        raise InvalidError("No such arch %r" % name)
    return arch


def update_version(session: AnySession, id: int, changes: UpdateOSVersionRequest) -> None:
    """Change the arches of an OS version."""
    osversion = repository.get_version(session, id)
    if osversion is None:
        raise NotFoundError("OS version %s does not exist" % id)
    if changes.arches is not MISSING:
        osversion.arches = list({_get_arch(session, name) for name in changes.arches or []})
    session.flush()


def update_major(session: AnySession, name: str, changes: UpdateOSMajorRequest) -> None:
    """Change the alias of an OS major."""
    osmajor = _get_major(session, name)
    if changes.alias is not MISSING:
        if changes.alias:
            _require_unused_alias(session, osmajor, changes.alias)
        osmajor.alias = changes.alias or None
    session.flush()


def _require_unused_alias(session: AnySession, osmajor: OSMajor, alias: str) -> None:
    existing = repository.get_major(session, alias)
    if existing is None:
        existing = repository.get_major_by_alias(session, alias)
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
