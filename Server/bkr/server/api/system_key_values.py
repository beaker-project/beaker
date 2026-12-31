# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from flask import jsonify, request

from bkr.common.helpers import utcnow
from bkr.server import identity
from bkr.server.api.systems import get_editable_system, get_system_by_fqdn
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    auth_required,
    read_json_request,
)
from bkr.server.key_types.repository import KeyRepository
from bkr.server.model import Key_Value_Int, Key_Value_String

_MAX_INT = 2**31 - 1
_MAX_TEXT_BYTES = 65535


def _key_value_id(key_value):
    return "%s-%s" % (key_value.key_type, key_value.id)


def _serialize_key_value(key_value):
    return {
        "id": _key_value_id(key_value),
        "key_name": key_value.key.key_name,
        "key_value": key_value.key_value,
    }


def list_key_values(system):
    """Return the key values of a system, sorted by key and value."""
    key_values = []
    for values in (system.key_values_int, system.key_values_string):
        key_values.extend(sorted(values, key=lambda value: value.key_value))
    key_values.sort(key=lambda value: value.key.key_name)
    return {"entries": [_serialize_key_value(value) for value in key_values]}


def _create_key_value(key, value):
    if not key.numeric:
        if not isinstance(value, str) or not value:
            raise BadRequest400("Value of key %s must be a non-empty string" % key.key_name)
        if len(value.encode("utf8")) > _MAX_TEXT_BYTES:
            raise BadRequest400("Value of key %s is too long" % key.key_name)
        return Key_Value_String(key, value)
    try:
        if isinstance(value, (bool, float)):
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        raise BadRequest400("Value of key %s must be an integer" % key.key_name)
    if abs(number) > _MAX_INT:
        raise BadRequest400("Value of key %s is out of range" % key.key_name)
    return Key_Value_Int(key, number)


def _record_change(system, action, old="", new=""):
    system.record_activity(
        user=identity.current.user,
        service="HTTP",
        action=action,
        field="Key/Value",
        old=old,
        new=new,
    )
    system.date_modified = utcnow()


@app.route("/systems/<fqdn>/key-values/", methods=["GET"])
def get_system_key_values(fqdn):
    return jsonify(list_key_values(get_system_by_fqdn(fqdn)))


@app.route("/systems/<fqdn>/key-values/", methods=["POST"])
@auth_required
def add_system_key_value(fqdn):
    system = get_editable_system(fqdn)
    data = read_json_request(request)
    key = KeyRepository(session).get_by_name(data.get("key_name"))
    if key is None:
        raise BadRequest400("Invalid key %s" % data.get("key_name"))
    key_value = _create_key_value(key, data.get("key_value"))
    if key.numeric:
        system.key_values_int.append(key_value)
    else:
        system.key_values_string.append(key_value)
    _record_change(system, "Added", new="%s/%s" % (key.key_name, key_value.key_value))
    session.flush()
    response = jsonify(_serialize_key_value(key_value))
    response.status_code = 201
    return response


@app.route("/systems/<fqdn>/key-values/<id>", methods=["DELETE"])
@auth_required
def delete_system_key_value(fqdn, id):
    system = get_editable_system(fqdn)
    for key_values in (system.key_values_int, system.key_values_string):
        for key_value in key_values:
            if _key_value_id(key_value) == id:
                _record_change(
                    system, "Removed", old="%s/%s" % (key_value.key.key_name, key_value.key_value)
                )
                key_values.remove(key_value)
                return "", 204
    raise NotFound404("Key value %s does not exist on %s" % (id, system.fqdn))
