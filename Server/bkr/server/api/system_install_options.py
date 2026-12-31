# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from flask import jsonify, request

from bkr.common.helpers import utcnow
from bkr.server import identity
from bkr.server.api.systems import get_editable_system, get_system_by_fqdn
from bkr.server.app import app
from bkr.server.flask_util import BadRequest400, NotFound404, auth_required, read_json_request
from bkr.server.model import (
    OSMajor,
    OSVersion,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
)

INSTALL_OPTIONS = ("ks_meta", "kernel_options", "kernel_options_post")
_MAX_INSTALL_OPTIONS_LENGTH = 1024


def _validate_install_options(entry):
    if not isinstance(entry, dict):
        raise BadRequest400("Each entry must be an object")
    options = {name: "" if entry.get(name) is None else entry[name] for name in INSTALL_OPTIONS}
    for name, value in options.items():
        if not isinstance(value, str):
            raise BadRequest400("%s must be a string" % name)
        if len(value) > _MAX_INSTALL_OPTIONS_LENGTH:
            raise BadRequest400(
                "%s must be at most %s characters" % (name, _MAX_INSTALL_OPTIONS_LENGTH)
            )
    return options


def _serialize(options, arch, osmajor=None, osversion=None):
    entry = {name: getattr(options, name) or "" for name in INSTALL_OPTIONS}
    entry["arch"] = arch.arch
    entry["osmajor"] = osmajor.osmajor if osmajor else None
    entry["osminor"] = osversion.osminor if osversion else None
    return entry


def _osminor_sort_key(osversion):
    osminor = osversion.osminor or ""
    return (0, int(osminor), "") if osminor.isdigit() else (1, 0, osminor)


def list_install_options(system):
    """
    Return the install options of a system, each arch followed by its families.

    An entry covers the whole arch if its osmajor is None, and the whole family if
    its osminor is None.
    """
    entries = []
    for arch in sorted(system.provisions, key=lambda arch: arch.arch):
        provision = system.provisions[arch]
        entries.append(_serialize(provision, arch))
        for osmajor in OSMajor.ordered_by_osmajor(provision.provision_families):
            family = provision.provision_families[osmajor]
            entries.append(_serialize(family, arch, osmajor))
            for osversion in sorted(family.provision_family_updates, key=_osminor_sort_key):
                entries.append(
                    _serialize(family.provision_family_updates[osversion], arch, osmajor, osversion)
                )
    return {"entries": entries}


def _find_level(system, arch, osmajor, osminor):
    """Return the arch, OS major and OS version with the given names."""
    arches = {a.arch: a for a in list(system.arch) + list(system.provisions)}
    if arch not in arches:
        raise NotFound404("System %s does not have arch %s" % (system.fqdn, arch))
    if osmajor is None:
        return arches[arch], None, None
    major = OSMajor.query.filter_by(osmajor=osmajor).first()
    if major is None:
        raise NotFound404("OS major %s does not exist" % osmajor)
    if osminor is None:
        return arches[arch], major, None
    version = OSVersion.query.filter_by(osmajor=major, osminor=osminor).first()
    if version is None:
        raise NotFound404("OS version %s.%s does not exist" % (osmajor, osminor))
    return arches[arch], major, version


def _find_options(system, level):
    arch, osmajor, osversion = level
    options = system.provisions.get(arch)
    if options is not None and osmajor is not None:
        options = options.provision_families.get(osmajor)
    if options is not None and osversion is not None:
        options = options.provision_family_updates.get(osversion)
    return options


def _record_changes(system, action, level, old, new):
    arch, osmajor, osversion = level
    target = "%s" % arch if osmajor is None else "%s/%s" % (arch, osversion or osmajor)
    for name in INSTALL_OPTIONS:
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action=action,
            field="InstallOption:%s:%s" % (name, target),
            old=old[name],
            new=new[name],
        )
    system.date_modified = utcnow()


def _get_or_create(collection, key, create):
    if key not in collection:
        collection[key] = create()
    return collection[key]


@app.route("/systems/<fqdn>/install-options/", methods=["GET"])
def get_system_install_options(fqdn):
    return jsonify(list_install_options(get_system_by_fqdn(fqdn)))


@app.route("/systems/<fqdn>/install-options/<arch>", methods=["PUT"])
@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>", methods=["PUT"])
@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>/<osminor>", methods=["PUT"])
@auth_required
def update_system_install_options(fqdn, arch, osmajor=None, osminor=None):
    system = get_editable_system(fqdn)
    level = arch, osmajor, osversion = _find_level(system, arch, osmajor, osminor)
    new = _validate_install_options(read_json_request(request))
    exists = _find_options(system, level) is not None
    options = _get_or_create(system.provisions, arch, lambda: Provision(arch=arch))
    if osmajor is not None:
        options = _get_or_create(
            options.provision_families, osmajor, lambda: ProvisionFamily(osmajor=osmajor)
        )
    if osversion is not None:
        options = _get_or_create(
            options.provision_family_updates,
            osversion,
            lambda: ProvisionFamilyUpdate(osversion=osversion),
        )
    old = {name: getattr(options, name) for name in INSTALL_OPTIONS}
    for name in INSTALL_OPTIONS:
        setattr(options, name, new[name])
    _record_changes(system, "Changed" if exists else "Added", level, old, new)
    return jsonify(_serialize(options, *level))


@app.route("/systems/<fqdn>/install-options/<arch>", methods=["DELETE"])
@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>", methods=["DELETE"])
@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>/<osminor>", methods=["DELETE"])
@auth_required
def delete_system_install_options(fqdn, arch, osmajor=None, osminor=None):
    """Delete the options of an arch, family or version, and everything under it."""
    system = get_editable_system(fqdn)
    level = arch, osmajor, osversion = _find_level(system, arch, osmajor, osminor)
    options = _find_options(system, level)
    if options is None:
        raise NotFound404("System %s has no such install options" % system.fqdn)
    _record_changes(
        system,
        "Removed",
        level,
        old={name: getattr(options, name) for name in INSTALL_OPTIONS},
        new=dict.fromkeys(INSTALL_OPTIONS),
    )
    if osmajor is None:
        del system.provisions[arch]
    elif osversion is None:
        del system.provisions[arch].provision_families[osmajor]
    else:
        family = system.provisions[arch].provision_families[osmajor]
        del family.provision_family_updates[osversion]
    return "", 204
