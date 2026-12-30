# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, request
from formencode.variabledecode import variable_decode
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.api.systems import list_systems, search_systems
from bkr.server.app import app
from bkr.server.flask_util import auth_required, convert_internal_errors
from bkr.server.model import DistroTree
from bkr.server.system_feeds import requested_searches
from bkr.server.system_list import redirect_form_searches, render_systems_grid
from bkr.server.util import absolute_url, url


@app.route("/reserve_system/", methods=["GET"], strict_slashes=False)
@auth_required
def reserve_system_page():
    distro_tree_id = request.args.get("distro_tree_id") or None
    params = {"distro_tree_id": distro_tree_id} if distro_tree_id else {}
    with convert_internal_errors():
        form_searches = requested_searches(variable_decode(request.args.to_dict()))
    if form_searches:
        return redirect_form_searches(form_searches, **params)
    message = None
    if distro_tree_id:
        try:
            distro_tree = DistroTree.by_id(int(distro_tree_id))
        except (NoResultFound, ValueError):
            response = redirect(absolute_url("/reserveworkflow/"))
            response.set_cookie("tg_flash", "Invalid distro tree id %s" % distro_tree_id)
            return response
        if not search_systems("available", distro_tree_id=distro_tree_id).count():
            message = "No Systems compatible with %s" % distro_tree
    return render_systems_grid(
        "Reserve Systems",
        message,
        grid_view_type="ReserveSystemsView",
        view_options={"reserve_params": params},
        grid_collection_data=list_systems("available", distro_tree_id),
        grid_collection_url=url("/systems", scope="available", **params),
    )
