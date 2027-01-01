# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.power_types.api import to_list_response
from bkr.server.power_types.repository import PowerTypeRepository
from bkr.server.power_types.schemas import PowerTypeListQuery
from bkr.server.util import url


@app.route("/powertypes/", methods=["GET"])
def power_types_page():
    user = identity.current.user
    query = PowerTypeListQuery()
    response = to_list_response(PowerTypeRepository(session).list(query), query)
    return render_template(
        "power_types.html",
        title="Power Types",
        power_types=response.model_dump(mode="json")["entries"],
        power_types_url=url("/power-types"),
        user_can_edit=user is not None and user.is_admin(),
    )
