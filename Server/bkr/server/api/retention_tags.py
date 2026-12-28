# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import re

import six
from flask import jsonify, request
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
from bkr.server.model import RetentionTag
from bkr.server.util import absolute_url

_TAG_PATTERN = re.compile(r'^[a-zA-Z0-9:._-]+$')
_MAX_EXPIRE_IN_DAYS = 2 ** 31 - 1


def _serialize_retention_tag(retention_tag):
    return {
        'tag': retention_tag.tag,
        'default': bool(retention_tag.default),
        'expire_in_days': retention_tag.expire_in_days,
        'needs_product': bool(retention_tag.needs_product),
    }


def _get_retention_tag(tag):
    try:
        return RetentionTag.by_tag(tag)
    except NoResultFound:
        raise NotFound404('Retention tag %s does not exist' % tag)


def _validate_tag(tag):
    if not isinstance(tag, six.string_types) or not tag:
        raise BadRequest400('Retention tag name must be a non-empty string')
    if len(tag) > 20:
        raise BadRequest400('Retention tag name must be at most 20 characters')
    if not _TAG_PATTERN.match(tag):
        raise BadRequest400('Retention tag name %s must match %s'
                            % (tag, _TAG_PATTERN.pattern))
    return tag


def _validate_boolean(name, value):
    if not isinstance(value, bool):
        raise BadRequest400('%s must be true or false' % name)
    return value


def _validate_expire_in_days(days):
    if isinstance(days, bool) or not isinstance(days, six.integer_types) \
            or not 0 <= days <= _MAX_EXPIRE_IN_DAYS:
        raise BadRequest400('expire_in_days must be an integer between 0 and %s'
                            % _MAX_EXPIRE_IN_DAYS)
    return days


def list_retention_tags():
    """Return one page of retention tags, filtered and sorted by the query string."""
    query = RetentionTag.query.order_by(RetentionTag.tag)
    result = json_collection(query, columns={
        'tag': RetentionTag.tag,
        'default': RetentionTag.is_default,
        'expire_in_days': RetentionTag.expire_in_days,
        'needs_product': RetentionTag.needs_product,
    })
    result['entries'] = [_serialize_retention_tag(retention_tag)
                         for retention_tag in result['entries']]
    return result


@app.route('/retention-tags', methods=['GET'])
def get_retention_tags():
    return jsonify(list_retention_tags())


@app.route('/retention-tags/<tag>', methods=['GET'])
def get_retention_tag(tag):
    return jsonify(_serialize_retention_tag(_get_retention_tag(tag)))


@app.route('/retention-tags', methods=['POST'])
@admin_auth_required
def create_retention_tag():
    data = read_json_request(request)
    if 'tag' not in data:
        raise BadRequest400('Missing tag key')
    tag = _validate_tag(data['tag'])
    default = _validate_boolean('default', data.get('default', False))
    needs_product = _validate_boolean('needs_product',
                                      data.get('needs_product', False))
    expire_in_days = _validate_expire_in_days(data.get('expire_in_days', 0))
    if RetentionTag.query.filter_by(tag=tag).count():
        raise BadRequest400('Retention tag %s already exists' % tag)
    with convert_internal_errors():
        retention_tag = RetentionTag(tag=tag, is_default=default,
                                     needs_product=needs_product,
                                     expire_in_days=expire_in_days)
        session.add(retention_tag)
    response = jsonify(_serialize_retention_tag(retention_tag))
    response.status_code = 201
    response.headers.add('Location', absolute_url('/retention-tags/%s' % tag))
    return response


@app.route('/retention-tags/<tag>', methods=['PATCH'])
@admin_auth_required
def update_retention_tag(tag):
    retention_tag = _get_retention_tag(tag)
    data = read_json_request(request)
    with convert_internal_errors():
        if 'tag' in data:
            new_tag = _validate_tag(data['tag'])
            if RetentionTag.query.filter(RetentionTag.tag == new_tag,
                                         RetentionTag.id != retention_tag.id).count():
                raise BadRequest400('Retention tag %s already exists' % new_tag)
            retention_tag.tag = new_tag
        if 'expire_in_days' in data:
            retention_tag.expire_in_days = _validate_expire_in_days(
                data['expire_in_days'])
        if 'needs_product' in data:
            retention_tag.needs_product = _validate_boolean(
                'needs_product', data['needs_product'])
        if 'default' in data:
            default = _validate_boolean('default', data['default'])
            if retention_tag.default and not default:
                raise BadRequest400('Retention tag %s is the default, '
                                    'make another tag the default instead' % tag)
            retention_tag.default = default
    return jsonify(_serialize_retention_tag(retention_tag))


@app.route('/retention-tags/<tag>', methods=['DELETE'])
@admin_auth_required
def delete_retention_tag(tag):
    retention_tag = _get_retention_tag(tag)
    if retention_tag.default:
        raise BadRequest400('Retention tag %s is the default' % tag)
    if not retention_tag.can_delete():
        raise BadRequest400('Retention tag %s is used by jobs' % tag)
    with convert_internal_errors():
        session.delete(retention_tag)
    return '', 204
