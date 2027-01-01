# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.distros import queries, service
from bkr.server.distros.api import to_details_response, to_list_response
from bkr.server.distros.schemas import DistroListQuery
from bkr.server.flask_util import (
    NotFound404,
    convert_internal_errors,
    html_page,
)
from bkr.server.search_redirects import indexed_searches, redirect_to_search, search_term
from bkr.server.util import absolute_url, url

_SEARCH_FORM_FIELDS = {
    "Created": "created_at",
    "Name": "name",
    "OSMajor": "osmajor",
    "OSMinor": "osminor",
    "Tag": "tags",
}


def _search_form_terms():
    if "simplesearch" in request.args:
        return [search_term("name", "contains", request.args["simplesearch"])]
    return [
        search_term(
            _SEARCH_FORM_FIELDS[search["table"]], search.get("operation"), search.get("value", "")
        )
        for search in indexed_searches(request.args, "distrosearch")
        if search.get("table") in _SEARCH_FORM_FIELDS
    ]


@html_page(app, "get_distros")
def distros_page():
    """Return the page with the list of distros."""
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return _render_distros_page()


@pages.validate()
def _render_distros_page(query: DistroListQuery):
    query = query.with_default_page_size(20)
    page = queries.list_distros(session, query)
    return render_template(
        "backgrid.html",
        title="Distros",
        grid_collection_type="Distros",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/distros/"),
        grid_view_type="DistrosView",
    )


@html_page(app, "get_distro")
def distro_page(distro_id):
    """Return the page of one distro."""
    can_edit = service.can_tag(identity.current.user)
    distro = queries.get_distro(session, distro_id)
    trees = queries.list_trees(session, distro_id)
    return render_template(
        "distro.html",
        value=distro,
        trees=trees,
        distro=to_details_response(distro, trees, can_edit).model_dump(mode="json"),
        distro_url=url("/distros/%s" % distro.id),
        can_edit=can_edit,
    )


@app.route("/distros/view", methods=["GET"])
def distro_by_id():
    distro_id = request.args.get("id", type=int)
    if distro_id is None:
        raise NotFound404("No such distro %s" % request.args.get("id"))
    return redirect(absolute_url("/distros/%s" % distro_id))


@app.route("/distros/name", methods=["GET"])
def distros_by_name():
    name = request.args["name"].replace("%", "*")
    return redirect(absolute_url("/distros/", q='name:"%s"' % name))
