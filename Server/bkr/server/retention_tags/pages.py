# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.retention_tags import queries
from bkr.server.retention_tags.api import to_list_response
from bkr.server.retention_tags.schemas import RetentionTagListQuery
from bkr.server.util import url


@app.route("/retentiontag/", methods=["GET"])
@app.route("/retentiontag/admin", methods=["GET"])
@pages.validate()
def retention_tags_page(query: RetentionTagListQuery):
    user = identity.current.user
    can_edit = user is not None and user.is_admin()
    query = query.with_default_page_size(20)
    page = queries.list_retention_tags(session, query)
    return render_template(
        "backgrid.html",
        title="Retention Tags",
        grid_collection_type="RetentionTags",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/retention-tags"),
        grid_view_type="RetentionTagsView",
        grid_add_label="Add",
        grid_add_view_type="RetentionTagModal" if can_edit else "null",
    )
