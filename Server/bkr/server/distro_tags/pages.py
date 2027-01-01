# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template

from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.distro_tags.api import to_list_response
from bkr.server.distro_tags.repository import DistroTagRepository
from bkr.server.distro_tags.schemas import DistroTagListQuery
from bkr.server.util import url


@app.route("/tags/", methods=["GET"])
@pages.validate()
def distro_tags_page(query: DistroTagListQuery):
    query = query.with_default_page_size(20)
    page = DistroTagRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Tags",
        grid_collection_type="DistroTags",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/tags"),
        grid_view_type="DistroTagsView",
    )
