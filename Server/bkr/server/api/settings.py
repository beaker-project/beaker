# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

import isodate
import six
from flask import jsonify, request
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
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
from bkr.server.model import ConfigItem
from bkr.server.util import absolute_url

_MAX_INT = 2 ** 31 - 1
_MAX_TEXT_BYTES = 2 ** 16 - 1


def _format_datetime(value):
    return isodate.datetime_isoformat(value.replace(tzinfo=isodate.UTC))


def _serialize_value(value):
    return {
        'id': value.id,
        'value': value.value,
        'valid_from_at': _format_datetime(value.valid_from),
        'modified_at': _format_datetime(value.modified),
        'user': value.user.user_name,
    }


def _serialize_config_item(item):
    next_value = item.next_value()
    return {
        'name': item.name,
        'description': item.description,
        'numeric': bool(item.numeric),
        'readonly': bool(item.readonly),
        'current_value': item.current_value(),
        'next_value': _serialize_value(next_value) if next_value else None,
    }


def _get_config_item(name):
    try:
        return ConfigItem.by_name(name)
    except NoResultFound:
        raise NotFound404('Setting %s does not exist' % name)


def _get_writable_config_item(name):
    item = _get_config_item(name)
    if item.readonly:
        raise BadRequest400('Setting %s is read-only' % name)
    return item


def _validate_value(item, value):
    if value is None:
        return value
    if item.numeric:
        if isinstance(value, bool) or not isinstance(value, six.integer_types) \
                or abs(value) > _MAX_INT:
            raise BadRequest400('Value of %s must be an integer between %s and %s'
                                % (item.name, -_MAX_INT, _MAX_INT))
    elif not isinstance(value, six.string_types):
        raise BadRequest400('Value of %s must be a string' % item.name)
    elif len(value.encode('utf8')) > _MAX_TEXT_BYTES:
        raise BadRequest400('Value of %s must be at most %s bytes'
                            % (item.name, _MAX_TEXT_BYTES))
    return value


def _parse_datetime(name, value):
    try:
        parsed = isodate.parse_datetime(value)
        if parsed.tzinfo is None:
            raise ValueError('missing timezone')
        return parsed.astimezone(isodate.UTC).replace(tzinfo=None, microsecond=0)
    except (AttributeError, TypeError, ValueError, OverflowError,
            isodate.ISO8601Error):
        raise BadRequest400('%s must be an RFC 3339 time with a timezone, '
                            'for example 2026-01-31T12:00:00Z' % name)


def _get_config_value(item, id):
    value = item.values().filter(item.value_class.id == id).first()
    if value is None:
        raise NotFound404('Setting %s has no value with id %s' % (item.name, id))
    return value


def list_config_items():
    """Return one page of settings, filtered and sorted by the query string."""
    query = ConfigItem.query.order_by(ConfigItem.name)
    result = json_collection(query, columns={
        'name': ConfigItem.name,
        'description': ConfigItem.description,
        'numeric': ConfigItem.numeric,
        'readonly': ConfigItem.readonly,
    })
    result['entries'] = [_serialize_config_item(item)
                         for item in result['entries']]
    return result


@app.route('/settings', methods=['GET'])
@admin_auth_required
def get_config_items():
    return jsonify(list_config_items())


@app.route('/settings/<name>', methods=['GET'])
@admin_auth_required
def get_config_item(name):
    return jsonify(_serialize_config_item(_get_config_item(name)))


@app.route('/settings/<name>/values', methods=['GET'])
@admin_auth_required
def get_config_values(name):
    item = _get_config_item(name)
    value_class = item.value_class
    query = item.values().order_by(value_class.valid_from.desc(),
                                   value_class.id.desc())
    result = json_collection(query, columns={
        'value': value_class.value,
        'valid_from_at': value_class.valid_from,
        'modified_at': value_class.modified,
    })
    result['entries'] = [_serialize_value(value) for value in result['entries']]
    return jsonify(result)


@app.route('/settings/<name>/values/<int:id>', methods=['GET'])
@admin_auth_required
def get_config_value(name, id):
    return jsonify(_serialize_value(_get_config_value(_get_config_item(name), id)))


@app.route('/settings/<name>/values', methods=['POST'])
@admin_auth_required
def create_config_value(name):
    item = _get_writable_config_item(name)
    data = read_json_request(request)
    if 'value' not in data:
        raise BadRequest400('Missing value key')
    new_value = _validate_value(item, data['value'])
    valid_from = None
    if data.get('valid_from_at') is not None:
        valid_from = _parse_datetime('valid_from_at', data['valid_from_at'])
        if valid_from < datetime.utcnow():
            raise BadRequest400('valid_from_at is in the past')
    with convert_internal_errors():
        value = item.value_class(item, new_value, identity.current.user,
                                 valid_from)
        session.add(value)
        session.flush()
        session.refresh(value)
    response = jsonify(_serialize_value(value))
    response.status_code = 201
    response.headers.add('Location', absolute_url(
        '/settings/%s/values/%s' % (item.name, value.id)))
    return response


@app.route('/settings/<name>/values/<int:id>', methods=['DELETE'])
@admin_auth_required
def delete_config_value(name, id):
    item = _get_writable_config_item(name)
    value = _get_config_value(item, id)
    if value.valid_from <= datetime.utcnow():
        raise BadRequest400('Cannot delete a value of %s which is already '
                            'in effect' % name)
    with convert_internal_errors():
        session.delete(value)
    return '', 204
