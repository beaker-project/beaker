# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.arches.repository import ArchRepository
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.os_versions import queries
from bkr.server.os_versions.api import to_list_response
from bkr.server.os_versions.schemas import OSVersionListQuery
from bkr.server.util import url


def _render_os_versions(query: OSVersionListQuery, can_edit: bool) -> str:
    query = query.with_default_page_size(20)
    page = queries.list_os_versions(session, query)
    return render_template(
        "backgrid.html",
        title="OS Versions",
        grid_collection_type="OSVersions",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/os-versions"),
        grid_view_type="OSVersionsView",
        grid_view_options={
            "can_edit": can_edit,
            "arches": [arch.arch for arch in ArchRepository(session).list_all()],
        },
    )


@app.route("/osversions/", methods=["GET"])
@pages.validate()
def os_versions_page(query: OSVersionListQuery):
    user = identity.current.user
    return _render_os_versions(query, can_edit=user is not None and user.is_admin())


@app.route("/distrofamily/", methods=["GET"])
@pages.validate()
def distro_family_page(query: OSVersionListQuery):
    return _render_os_versions(query, can_edit=False)
