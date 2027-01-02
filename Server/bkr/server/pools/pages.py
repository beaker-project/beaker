# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import html_page
from bkr.server.pools.api import get_pool_by_name, to_list_response, to_response
from bkr.server.pools.repository import SystemPoolRepository
from bkr.server.pools.schemas import PoolListQuery


@html_page(app, "get_pools")
@pages.validate()
def pools_page(query: PoolListQuery):
    user = identity.current.user
    query = query.with_default_page_size(20)
    page = SystemPoolRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Pools",
        grid_collection_type="SystemPools",
        grid_collection_data=to_list_response(page, query, user).model_dump(mode="json"),
        grid_collection_url=request.path,
        grid_view_type="PoolsView",
        grid_add_label="Create",
        grid_add_view_type="PoolCreateModal" if user else "null",
    )


@html_page(app, "get_pool")
def pool_page(pool_name):
    pool = get_pool_by_name(pool_name)
    return render_template(
        "system_pool.html",
        title=pool.name,
        system_pool=pool,
        pool_data=to_response(pool, identity.current.user).model_dump(mode="json"),
    )
