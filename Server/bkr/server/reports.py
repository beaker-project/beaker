
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging

import pkg_resources
from turbogears import controllers

from bkr.server.api.reservations import list_reservations
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.rpc import _NAMESPACES
from bkr.server.util import url

log = logging.getLogger(__name__)

class Reports(controllers.Controller):
    exposed = True

    extension_controllers = []
    for entry_point in pkg_resources.iter_entry_points('bkr.controllers.reports'):
        controller = entry_point.load()
        log.info('Attaching reports extension controller %s as %s',
                controller, entry_point.name)
        extension_controllers.append(controller)
        locals()[entry_point.name] = controller
        _NAMESPACES['reports.' + entry_point.name] = controller


@app.route('/reports/', methods=['GET'])
def reserve_report_page():
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Reserve Report',
        'grid_collection_type': 'Reservations',
        'grid_collection_data': list_reservations(),
        'grid_collection_url': url('/reservations'),
        'grid_view_type': 'ReservationsView',
    })
