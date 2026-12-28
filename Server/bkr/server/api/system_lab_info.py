# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime
from decimal import Decimal

import six
from flask import jsonify, request

from bkr.server import identity
from bkr.server.api.systems import get_editable_system, get_system_by_fqdn
from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    auth_required,
    read_json_request,
)
from bkr.server.model import LabInfo

_COSTS = ('orig_cost', 'curr_cost')
_MAX_COST = 10 ** 14
_MAX_INTEGER = 10 ** 10


def describe_lab_info(system):
    """Return the lab info of a system, where unknown values are None."""
    data = {}
    for field in LabInfo.fields:
        value = getattr(system.labinfo, field) if system.labinfo else None
        if value is not None and field != 'dimensions':
            value = float(value) if field in _COSTS else int(value)
        data[field] = value
    return data


def _parse_value(field, value):
    if value is None:
        return None
    if field == 'dimensions':
        if not isinstance(value, six.string_types) or len(value) > 255:
            raise BadRequest400('dimensions must be a string of at most 255 characters')
        return value
    if field in _COSTS:
        number_types, limit = six.integer_types + (float,), _MAX_COST
    else:
        number_types, limit = six.integer_types, _MAX_INTEGER
    if isinstance(value, bool) or not isinstance(value, number_types):
        raise BadRequest400('%s must be %s' % (
            field, 'a number' if field in _COSTS else 'an integer'))
    if not abs(value) < limit:
        raise BadRequest400('%s is out of range' % field)
    return Decimal(value).quantize(Decimal('0.01')) if field in _COSTS else value


@app.route('/systems/<fqdn>/lab-info', methods=['GET'])
def get_system_lab_info(fqdn):
    return jsonify(describe_lab_info(get_system_by_fqdn(fqdn)))


@app.route('/systems/<fqdn>/lab-info', methods=['PATCH'])
@auth_required
def update_system_lab_info(fqdn):
    system = get_editable_system(fqdn)
    data = read_json_request(request)
    values = [(field, _parse_value(field, data[field]))
              for field in LabInfo.fields if field in data]
    for field, new in values:
        old = getattr(system.labinfo, field) if system.labinfo else None
        if new == old:
            continue
        if not system.labinfo:
            system.labinfo = LabInfo()
        setattr(system.labinfo, field, new)
        system.record_activity(user=identity.current.user, service=u'HTTP',
                               action=u'Changed', field=six.text_type(field),
                               old=six.text_type(old) if old is not None else None,
                               new=six.text_type(new) if new is not None else None)
        system.date_modified = datetime.utcnow()
    return jsonify(describe_lab_info(system))
