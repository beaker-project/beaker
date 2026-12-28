# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import six
from flask import jsonify, request
from sqlalchemy import and_, or_
from sqlalchemy.orm import contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.app import app
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    admin_auth_required,
    convert_internal_errors,
    json_collection,
    read_json_request,
)
from bkr.server.model import Arch, OSMajor, OSMajorInstallOptions, OSVersion

_INSTALL_OPTIONS = ('ks_meta', 'kernel_options', 'kernel_options_post')
_MAX_ALIAS_LENGTH = 25
_MAX_INSTALL_OPTIONS_LENGTH = 1024


def _serialize_arches(arches):
    return sorted(arch.arch for arch in arches)


def _serialize_os_version(osversion):
    return {
        'id': osversion.id,
        'osmajor': osversion.osmajor.osmajor,
        'alias': osversion.osmajor.alias,
        'osminor': osversion.osminor,
        'arches': _serialize_arches(osversion.arches),
    }


def _serialize_os_major(osmajor):
    return {
        'osmajor': osmajor.osmajor,
        'alias': osmajor.alias,
        'arches': _serialize_arches(osmajor.arches()),
    }


def _serialize_install_options(osmajor):
    query = OSMajorInstallOptions.query.filter_by(osmajor_id=osmajor.id)
    entries = []
    for options in query:
        entry = {name: getattr(options, name) or '' for name in _INSTALL_OPTIONS}
        entry['arch'] = options.arch.arch if options.arch else None
        entries.append(entry)
    return {'entries': sorted(entries, key=lambda entry: entry['arch'] or '')}


def _get_os_version(id):
    try:
        return OSVersion.by_id(id)
    except NoResultFound:
        raise NotFound404('OS version %s does not exist' % id)


def _get_os_major(name):
    try:
        return OSMajor.by_name(name)
    except NoResultFound:
        raise NotFound404('OS major %s does not exist' % name)


def _get_arch(name):
    if not isinstance(name, six.string_types):
        raise BadRequest400('Arch name must be a string')
    return Arch.by_name(name)


def _validate_alias(osmajor, alias):
    if alias is None or alias == '':
        return None
    if not isinstance(alias, six.string_types):
        raise BadRequest400('Alias must be a string or null')
    if len(alias) > _MAX_ALIAS_LENGTH:
        raise BadRequest400('Alias must be at most %s characters' % _MAX_ALIAS_LENGTH)
    existing = OSMajor.query.filter(or_(
        OSMajor.osmajor == alias,
        and_(OSMajor.alias == alias, OSMajor.id != osmajor.id))).first()
    if existing:
        raise BadRequest400('Cannot save alias %s, it is already used by %s'
                            % (alias, existing.osmajor))
    return alias


def _validate_install_options(entry):
    if not isinstance(entry, dict):
        raise BadRequest400('Each entry must be an object')
    options = {name: '' if entry.get(name) is None else entry[name]
               for name in _INSTALL_OPTIONS}
    for name, value in options.items():
        if not isinstance(value, six.string_types):
            raise BadRequest400('%s must be a string' % name)
        if len(value) > _MAX_INSTALL_OPTIONS_LENGTH:
            raise BadRequest400('%s must be at most %s characters'
                                % (name, _MAX_INSTALL_OPTIONS_LENGTH))
    return options


def list_os_versions():
    """Return one page of OS versions, filtered and sorted by the query string."""
    query = (
        OSVersion.query.join(OSVersion.osmajor)
        .options(contains_eager(OSVersion.osmajor), subqueryload(OSVersion.arches))
        .order_by(OSMajor.osmajor, OSVersion.osminor))
    result = json_collection(query, columns={
        'id': OSVersion.id,
        'osmajor': OSMajor.osmajor,
        'alias': OSMajor.alias,
        'osminor': OSVersion.osminor,
    })
    result['entries'] = [_serialize_os_version(osversion)
                         for osversion in result['entries']]
    return result


@app.route('/os-versions', methods=['GET'])
def get_os_versions():
    return jsonify(list_os_versions())


@app.route('/os-versions/<int:id>', methods=['GET'])
def get_os_version(id):
    return jsonify(_serialize_os_version(_get_os_version(id)))


@app.route('/os-versions/<int:id>', methods=['PATCH'])
@admin_auth_required
def update_os_version(id):
    osversion = _get_os_version(id)
    data = read_json_request(request)
    if 'arches' in data:
        arches = [] if data['arches'] is None else data['arches']
        if not isinstance(arches, list):
            raise BadRequest400('arches must be a list or null')
        with convert_internal_errors():
            osversion.arches = list({_get_arch(name) for name in arches})
    return jsonify(_serialize_os_version(osversion))


@app.route('/os-majors/<name>', methods=['GET'])
def get_os_major(name):
    return jsonify(_serialize_os_major(_get_os_major(name)))


@app.route('/os-majors/<name>', methods=['PATCH'])
@admin_auth_required
def update_os_major(name):
    osmajor = _get_os_major(name)
    data = read_json_request(request)
    if 'alias' in data:
        osmajor.alias = _validate_alias(osmajor, data['alias'])
    return jsonify(_serialize_os_major(osmajor))


@app.route('/os-majors/<name>/install-options', methods=['GET'])
@admin_auth_required
def get_os_major_install_options(name):
    return jsonify(_serialize_install_options(_get_os_major(name)))


@app.route('/os-majors/<name>/install-options', methods=['PUT'])
@admin_auth_required
def replace_os_major_install_options(name):
    osmajor = _get_os_major(name)
    data = read_json_request(request)
    if not isinstance(data.get('entries'), list):
        raise BadRequest400('entries must be a list')
    new_options = {}
    with convert_internal_errors():
        for entry in data['entries']:
            options = _validate_install_options(entry)
            arch = entry.get('arch')
            arch_id = None if arch is None else _get_arch(arch).id
            if arch_id in new_options:
                raise BadRequest400('More than one entry for arch %s' % arch)
            new_options[arch_id] = options
    for existing in OSMajorInstallOptions.query.filter_by(osmajor_id=osmajor.id):
        if existing.arch_id not in new_options:
            session.delete(existing)
    for arch_id, options in new_options.items():
        install_options = OSMajorInstallOptions.lazy_create(
            osmajor_id=osmajor.id, arch_id=arch_id)
        for option, value in options.items():
            setattr(install_options, option, value)
    session.flush()
    return jsonify(_serialize_install_options(osmajor))
