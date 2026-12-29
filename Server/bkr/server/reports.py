
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server.api.reservations import list_reservations
from bkr.server.app import app
from bkr.server.util import url


@app.route('/reports/', methods=['GET'])
def reserve_report_page():
    return render_template(
        'backgrid.html',
        title=u'Reserve Report',
        grid_collection_type='Reservations',
        grid_collection_data=list_reservations(),
        grid_collection_url=url('/reservations'),
        grid_view_type='ReservationsView',
    )
