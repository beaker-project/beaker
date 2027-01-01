# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.key_types.api import to_list_response
from bkr.server.key_types.repository import KeyRepository
from bkr.server.key_types.schemas import KeyTypeListQuery
from bkr.server.util import url


@app.route("/keytypes/", methods=["GET"])
@pages.validate()
def key_types_page(query: KeyTypeListQuery):
    user = identity.current.user
    can_edit = user is not None and user.is_admin()
    query = query.with_default_page_size(20)
    page = KeyRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Key Types",
        grid_collection_type="KeyTypes",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/key-types"),
        grid_view_type="KeyTypesView",
        grid_add_label="Add",
        grid_add_view_type="KeyTypeModal" if can_edit else "null",
    )
