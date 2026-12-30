# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify, request
from sqlalchemy.orm import contains_eager

from bkr.server import identity
from bkr.server.api.systems import get_editable_system, get_system_by_fqdn
from bkr.server.app import app
from bkr.server.flask_util import BadRequest400, auth_required, read_json_request
from bkr.server.model import ExcludeOSMajor, ExcludeOSVersion, OSMajor, OSVersion


def _entry_key(exclusion):
    if isinstance(exclusion, ExcludeOSMajor):
        return exclusion.arch.arch, exclusion.osmajor.osmajor, None
    osversion = exclusion.osversion
    return exclusion.arch.arch, osversion.osmajor.osmajor, osversion.osminor or ""


def _find_exclusions(system):
    return [
        exclusion
        for exclusion in system.excluded_osmajor + system.excluded_osversion
        if exclusion.arch in system.arch
    ]


def list_excluded_families(system):
    """
    Return the OS families and versions which the system is excluded from.

    An entry covers the whole family if its osminor is None.
    """
    keys = set(_entry_key(exclusion) for exclusion in _find_exclusions(system))
    return {
        "entries": [
            {"arch": arch, "osmajor": osmajor, "osminor": osminor}
            for arch, osmajor, osminor in sorted(
                keys, key=lambda key: (key[0], key[1], key[2] is not None, key[2] or "")
            )
        ]
    }


def _parse_entry(entry):
    if not isinstance(entry, dict):
        raise BadRequest400("Each entry must be an object")
    key = tuple(entry.get(name) for name in ("arch", "osmajor", "osminor"))
    if not all(isinstance(value, str) for value in key[:2]) or not (
        key[2] is None or isinstance(key[2], str)
    ):
        raise BadRequest400(
            "Each entry must have a string arch and osmajor, and a string or null osminor"
        )
    return key


def _find_excludable(key, arches, osmajors, osversions):
    arch, osmajor, osminor = key
    if arch not in arches:
        raise BadRequest400("The system does not have arch %s" % arch)
    if osmajor not in osmajors:
        raise BadRequest400("No such OS major %s" % osmajor)
    if osminor is None:
        return osmajors[osmajor]
    if (osmajor, osminor) not in osversions:
        raise BadRequest400("No such OS version %s.%s" % (osmajor, osminor))
    return osversions[osmajor, osminor]


def _describe(key):
    arch, osmajor, osminor = key
    family = osmajor if osminor is None else "%s.%s" % (osmajor, osminor)
    return "%s/%s" % (family, arch)


def _record_change(system, action, old="", new=""):
    system.record_activity(
        user=identity.current.user,
        service="HTTP",
        action=action,
        field="Excluded_families",
        old=old,
        new=new,
    )


@app.route("/systems/<fqdn>/excluded-families", methods=["GET"])
def get_system_excluded_families(fqdn):
    return jsonify(list_excluded_families(get_system_by_fqdn(fqdn)))


@app.route("/systems/<fqdn>/excluded-families", methods=["PUT"])
@auth_required
def update_system_excluded_families(fqdn):
    """Replace the whole list of excluded families."""
    system = get_editable_system(fqdn)
    entries = read_json_request(request).get("entries")
    if not isinstance(entries, list):
        raise BadRequest400("entries must be a list")
    wanted = set(_parse_entry(entry) for entry in entries)
    current = {}
    for exclusion in _find_exclusions(system):
        current.setdefault(_entry_key(exclusion), []).append(exclusion)

    arches = {arch.arch: arch for arch in system.arch}
    osmajors = {osmajor.osmajor: osmajor for osmajor in OSMajor.query}
    osversions = {
        (osversion.osmajor.osmajor, osversion.osminor or ""): osversion
        for osversion in OSVersion.query.join(OSVersion.osmajor).options(
            contains_eager(OSVersion.osmajor)
        )
    }
    added = [
        (key, _find_excludable(key, arches, osmajors, osversions))
        for key in wanted
        if key not in current
    ]
    for key, excludable in added:
        arch = arches[key[0]]
        if isinstance(excludable, OSMajor):
            system.excluded_osmajor.append(ExcludeOSMajor(arch=arch, osmajor=excludable))
        else:
            system.excluded_osversion.append(ExcludeOSVersion(arch=arch, osversion=excludable))
        _record_change(system, "Added", new=_describe(key))
    for key, exclusions in current.items():
        if key in wanted:
            continue
        for exclusion in exclusions:
            if isinstance(exclusion, ExcludeOSMajor):
                system.excluded_osmajor.remove(exclusion)
            else:
                system.excluded_osversion.remove(exclusion)
        _record_change(system, "Removed", old=_describe(key))
    return jsonify(list_excluded_families(system))
