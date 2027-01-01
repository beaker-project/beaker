# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import html_page
from bkr.server.util import url
from bkr.server.watchdogs.api import to_list_response
from bkr.server.watchdogs.repository import WatchdogRepository
from bkr.server.watchdogs.schemas import WatchdogListQuery


@html_page(app, "get_watchdogs")
@pages.validate()
def watchdogs_page(query: WatchdogListQuery):
    """Return the page with the list of active watchdogs."""
    query = query.with_default_page_size(20)
    page = WatchdogRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Watchdogs",
        grid_collection_type="Watchdogs",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/watchdogs/"),
        grid_view_type="WatchdogsView",
    )
