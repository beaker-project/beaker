# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import html_page
from bkr.server.pools.api import get_pool_by_name, list_pools


@html_page(app, "get_pools")
def pools_page():
    return render_template(
        "backgrid.html",
        title="Pools",
        grid_collection_type="SystemPools",
        grid_collection_data=list_pools(),
        grid_collection_url=request.path,
        grid_view_type="PoolsView",
        grid_add_label="Create",
        grid_add_view_type="PoolCreateModal" if not identity.current.anonymous else "null",
    )


@html_page(app, "get_pool")
def pool_page(pool_name):
    pool = get_pool_by_name(pool_name)
    return render_template("system_pool.html", title=pool.name, system_pool=pool)
