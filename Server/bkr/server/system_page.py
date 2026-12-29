
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, request
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import subqueryload

from bkr.server import identity
from bkr.server.api.system_excluded_families import list_excluded_families
from bkr.server.api.system_install_options import list_install_options
from bkr.server.api.system_key_values import list_key_values
from bkr.server.api.system_lab_info import describe_lab_info
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.flask_util import render_tg_template
from bkr.server.model import DistroTag, OSMajor, System
from bkr.server.util import absolute_url
from bkr.server.widgets import SystemDetails


def _redirect_to_systems(message):
    response = redirect(absolute_url('/'))
    response.set_cookie('tg_flash', message)
    return response


def _render_page(system):
    user = identity.current.user
    return render_tg_template('bkr.server.templates.system', {
        'title': system.fqdn,
        'readonly': not user or not system.can_edit(user),
        'value': system,
        'key_values': list_key_values(system),
        # Lab Info is deprecated, only show it if the system has existing data
        'lab_info': describe_lab_info(system) if system.labinfo else None,
        'excluded_families': list_excluded_families(system),
        'install_options': list_install_options(system),
        'families': [
            {'osmajor': osmajor.osmajor,
             'osminors': [osversion.osminor or u'' for osversion in osmajor.osversions]}
            for osmajor in OSMajor.ordered_by_osmajor(
                OSMajor.query.options(subqueryload(OSMajor.osversions)))],
        'details_widget': SystemDetails(),
        'distro_picker_options': {
            'tag': [tag.tag for tag in DistroTag.used()],
            'osmajor': [osmajor.osmajor for osmajor in
                        OSMajor.ordered_by_osmajor(OSMajor.in_lab(system.lab_controller))],
        },
    })


def render_system_page(fqdn):
    try:
        system = System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        return _redirect_to_systems(u'Unable to find %s' % fqdn)
    return _render_page(system)


@app.route('/view', methods=['GET'], strict_slashes=False)
def system_page_by_id():
    if request.args.get('fqdn'):
        return render_system_page(request.args['fqdn'])
    system_id = request.args.get('id')
    if not system_id:
        return _redirect_to_systems(u'No given system to view')
    try:
        system = System.by_id(system_id, identity.current.user)
    except InvalidRequestError:
        return _redirect_to_systems(u'Unable to find system with id of %s' % system_id)
    return _render_page(system)
