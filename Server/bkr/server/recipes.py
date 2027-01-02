# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import render_template, request

from bkr.server.api.recipes import list_possible_systems, list_recipes
from bkr.server.flask_util import convert_internal_errors
from bkr.server.search_redirects import indexed_searches, redirect_to_search, search_term
from bkr.server.util import url

_SEARCH_FORM_FIELDS = {
    "Arch": "arch",
    "Distro": "distro",
    "Id": "id",
    "Result": "result",
    "Status": "status",
    "System": "system",
    "Whiteboard": "whiteboard",
}


def _search_form_terms():
    if request.args.get("simplesearch"):
        return [search_term("id", "is", request.args["simplesearch"])]
    if "recipesearch.quick_search" in request.args:
        table, operation, value = request.args["recipesearch.quick_search"].split("-")
        searches = [{"table": table, "operation": operation, "value": value}]
    else:
        searches = indexed_searches(request.args, "recipesearch")
    return [
        search_term(
            _SEARCH_FORM_FIELDS[search["table"]], search.get("operation"), search.get("value", "")
        )
        for search in searches
        if search.get("table") in _SEARCH_FORM_FIELDS
    ]


def render_recipes_page(*criteria):
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return render_template(
        "backgrid.html",
        title="Recipes",
        grid_collection_type="Recipes",
        grid_collection_data=list_recipes(*criteria),
        grid_collection_url=request.path,
        grid_view_type="RecipesView",
    )


def render_possible_systems_page(recipe):
    return render_template(
        "backgrid.html",
        title="Recipe Systems",
        grid_collection_type="PossibleSystems",
        grid_collection_data=list_possible_systems(recipe),
        grid_collection_url=url("/recipes/systems", recipe_id=recipe.id),
        grid_view_type="PossibleSystemsView",
    )
