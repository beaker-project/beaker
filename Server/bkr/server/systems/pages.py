# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.systems import queries
from bkr.server.systems.api import to_reservation_list_response
from bkr.server.systems.schemas import ReservationListQuery
from bkr.server.util import url


@app.route("/reports/", methods=["GET"])
@pages.validate()
def reserve_report_page(query: ReservationListQuery):
    query = query.with_default_page_size(20)
    page = queries.list_open_reservations(session, query, identity.current.user)
    return render_template(
        "backgrid.html",
        title="Reserve Report",
        grid_collection_type="Reservations",
        grid_collection_data=to_reservation_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/reservations"),
        grid_view_type="ReservationsView",
    )
