# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.configuration import queries
from bkr.server.configuration.api import to_list_response
from bkr.server.configuration.schemas import SettingListQuery
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import auth_required
from bkr.server.util import absolute_url, url


@app.route("/configuration/", methods=["GET"])
@auth_required
@pages.validate()
def configuration_page(query: SettingListQuery):
    if not identity.current.user.is_admin():
        return redirect(absolute_url("/forbidden", reason="Not member of group: admin"))
    query = query.with_default_page_size(20)
    page = queries.list_settings(session, query)
    return render_template(
        "backgrid.html",
        title="Configuration",
        grid_collection_type="Settings",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/settings"),
        grid_view_type="SettingsView",
    )
