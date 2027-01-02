# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.distro_trees.api import load_distro_tree, to_details_response, to_list_response
from bkr.server.distro_trees.repository import DistroTreeRepository
from bkr.server.distro_trees.schemas import DistroTreeListQuery
from bkr.server.flask_util import convert_internal_errors, html_page
from bkr.server.model import LabController
from bkr.server.search_redirects import indexed_searches, redirect_to_search, search_term
from bkr.server.util import url

_SEARCH_FORM_FIELDS = {
    "Arch": "arch",
    "Created": "created_at",
    "Name": "distro",
    "OSMajor": "osmajor",
    "OSMinor": "osminor",
    "Tag": "tags",
    "Variant": "variant",
}


def _search_form_terms():
    if "simplesearch" in request.args:
        return [search_term("distro", "contains", request.args["simplesearch"])]
    return [
        search_term(
            _SEARCH_FORM_FIELDS[search["table"]], search.get("operation"), search.get("value", "")
        )
        for search in indexed_searches(request.args, "search")
        if search.get("table") in _SEARCH_FORM_FIELDS
    ]


@html_page(app, "get_distro_trees")
def distro_trees_page():
    """Return the page with the list of distro trees."""
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return _render_distro_trees_page()


@pages.validate()
def _render_distro_trees_page(query: DistroTreeListQuery):
    query = query.with_default_page_size(20)
    page = DistroTreeRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Distro Trees",
        grid_collection_type="DistroTrees",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/distrotrees/"),
        grid_view_type="DistroTreesView",
    )


@html_page(app, "get_distro_tree")
def distro_tree_page(distro_tree_id):
    """Return the page of one distro tree."""
    distro_tree = load_distro_tree(distro_tree_id)
    data = to_details_response(distro_tree, identity.current.user)
    lab_controllers = LabController.query.filter_by(removed=None).order_by(LabController.fqdn)
    return render_template(
        "distrotree.html",
        value=distro_tree,
        distro_tree=data.model_dump(mode="json"),
        distro_tree_url=url("/distrotrees/%s" % distro_tree.id),
        can_edit=data.can_edit,
        lab_controllers=[lab_controller.fqdn for lab_controller in lab_controllers],
    )
