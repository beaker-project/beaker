# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import re

from flask import make_response, redirect, request

from bkr.server import identity
from bkr.server.api.systems import list_systems
from bkr.server.flask_util import render_tg_template
from bkr.server.model import Key
from bkr.server.util import absolute_url, url

_OLD_SEARCH_FIELDS = {
    'System/Added': 'added_at',
    'System/Arch': 'arches',
    'System/Group': 'pools',
    'System/Hypervisor': 'hypervisor',
    'System/LabController': 'lab_controller',
    'System/LastInventoried': 'inventoried_at',
    'System/Lender': 'lender',
    'System/LoanComment': 'loan_comment',
    'System/LoanedTo': 'loaned_to',
    'System/Location': 'location',
    'System/Memory': 'memory',
    'System/Model': 'model',
    'System/Name': 'fqdn',
    'System/Notes': 'notes',
    'System/NumaNodes': 'numa_nodes',
    'System/Owner': 'owner',
    'System/Pools': 'pools',
    'System/PowerType': 'power_type',
    'System/Reserved': 'reserved_at',
    'System/SerialNumber': 'serial',
    'System/Status': 'status',
    'System/Type': 'type',
    'System/User': 'user',
    'System/Vendor': 'vendor',
    'CPU/Cores': 'cpu.cores',
    'CPU/Family': 'cpu.family',
    'CPU/Flags': 'cpu.flags',
    'CPU/Hyper': 'cpu.hyper',
    'CPU/Model': 'cpu.model',
    'CPU/ModelName': 'cpu.model_name',
    'CPU/Processors': 'cpu.processors',
    'CPU/Sockets': 'cpu.sockets',
    'CPU/Speed': 'cpu.speed',
    'CPU/Stepping': 'cpu.stepping',
    'CPU/Vendor': 'cpu.vendor',
    'Devices/Description': 'devices.description',
    'Devices/Device_id': 'devices.device_id',
    'Devices/Driver': 'devices.driver',
    'Devices/Subsys_device_id': 'devices.subsys_device_id',
    'Devices/Subsys_vendor_id': 'devices.subsys_vendor_id',
    'Devices/Vendor_id': 'devices.vendor_id',
    'Disk/Model': 'disks.model',
    'Disk/PhysicalSectorSize': 'disks.phys_sector_size',
    'Disk/SectorSize': 'disks.sector_size',
    'Disk/Size': 'disks.size',
}


def _move_date(value, days):
    try:
        date = datetime.datetime.strptime(value, '%Y-%m-%d')
    except ValueError:
        return value
    return (date + datetime.timedelta(days=days)).strftime('%Y-%m-%d')


def _quote(value):
    if re.match(r'[\w*./@-]+$', value, re.UNICODE):
        return value
    return u'"%s"' % re.sub(r'[\'"]', '*', value)


def _translate_old_search(search):
    table = search.get('table')
    if table == 'Key/Value':
        field = u'key.%s' % search.get('keyvalue')
    elif table in _OLD_SEARCH_FIELDS:
        field = _OLD_SEARCH_FIELDS[table]
    else:
        return None
    operation = search.get('operation')
    value = search.get('value', u'').strip()
    if field == 'cpu.hyper':
        value = {'0': u'false', '1': u'true'}.get(value, value)
    if not value:
        return (u'%s:*' if operation == 'is not' else u'-%s:*') % field
    if operation == 'is':
        return u'%s:%s' % (field, _quote(value))
    if operation == 'is not':
        return u'-%s:%s' % (field, _quote(value))
    if operation == 'contains':
        return u'%s:%s' % (field, _quote(u'*%s*' % value))
    if operation == 'less than':
        return u'%s:[* TO %s}' % (field, value)
    if operation == 'greater than':
        return u'%s:{%s TO *]' % (field, value)
    if operation == 'before':
        return u'%s:[* TO %s]' % (field, _move_date(value, -1))
    if operation == 'after':
        return u'%s:[%s TO *]' % (field, _move_date(value, 1))
    return None


def redirect_old_searches(searches, **params):
    """Redirect a search from the old form to the same search in the current syntax."""
    terms = [_translate_old_search(search) for search in searches]
    return redirect(absolute_url(
        request.path, q=u' '.join(term for term in terms if term), **params))


def render_systems_grid(title, message=None, view_options=None, **template_vars):
    """Render a page with a grid of systems.

    The message left by a redirect from another page is shown, if there is one.
    """
    logged_in = identity.current.user is not None
    options = {
        'keys': [{'name': key.key_name, 'numeric': bool(key.numeric)}
                 for key in Key.query.order_by(Key.key_name)
                 if key.key_name not in Key.obsoleted_keys],
    }
    options.update(view_options or {})
    data = {
        'title': title,
        'tg_flash': request.cookies.get('tg_flash') or message,
        'grid_collection_type': 'Systems',
        'grid_view_type': 'SystemsView',
        'grid_view_options': options,
        'grid_add_label': u'Add',
        'grid_add_view_type': 'SystemAddModal' if logged_in else 'null',
    }
    data.update(template_vars)
    response = make_response(render_tg_template('bkr.server.templates.backgrid', data))
    if 'tg_flash' in request.cookies:
        response.delete_cookie('tg_flash')
    return response


def render_systems_page(title, scope, old_searches):
    """Render the page listing the systems in the given scope."""
    if old_searches:
        return redirect_old_searches(old_searches)
    return render_systems_grid(
        title,
        atom_url=absolute_url(request.path, tg_format='atom',
                              list_tgp_order='-date_modified', q=request.args.get('q')),
        grid_collection_data=list_systems(scope),
        grid_collection_url=url('/systems', scope=scope))
