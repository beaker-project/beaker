# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import redirect, request
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.api.systems import search_systems
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.flask_util import auth_required, convert_internal_errors
from bkr.server.model import DistroTree
from bkr.server.system_feeds import requested_searches
from bkr.server.system_list import list_page_systems, redirect_form_searches, render_systems_grid
from bkr.server.systems.schemas import SystemsPageQuery
from bkr.server.util import absolute_url, url


@pages.validate()
def _render_reserve_system_page(message, params, query: SystemsPageQuery):
    return render_systems_grid(
        "Reserve Systems",
        message,
        grid_view_type="ReserveSystemsView",
        view_options={"reserve_params": params},
        grid_collection_data=list_page_systems(query, scope="available", **params),
        grid_collection_url=url("/systems", scope="available", **params),
    )


@app.route("/reserve_system/", methods=["GET"], strict_slashes=False)
@auth_required
def reserve_system_page():
    distro_tree_id = request.args.get("distro_tree_id") or None
    params = {"distro_tree_id": distro_tree_id} if distro_tree_id else {}
    with convert_internal_errors():
        form_searches = requested_searches(request.args)
    if form_searches:
        return redirect_form_searches(form_searches, **params)
    message = None
    if distro_tree_id:
        try:
            distro_tree = DistroTree.by_id(int(distro_tree_id))
        except NoResultFound, ValueError:
            response = redirect(absolute_url("/reserveworkflow/"))
            response.set_cookie("tg_flash", "Invalid distro tree id %s" % distro_tree_id)
            return response
        if not search_systems("available", distro_tree_id=distro_tree_id).count():
            message = "No Systems compatible with %s" % distro_tree
    return _render_reserve_system_page(message, params)
