# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import jsonify, render_template, request
from flask import redirect as flask_redirect
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.recipes import list_possible_systems, list_recipes
from bkr.server.app import app
from bkr.server.flask_util import (
    Forbidden403,
    NotFound404,
    auth_required,
    convert_internal_errors,
    read_json_request,
    request_wants_json,
)
from bkr.server.model import (
    Recipe,
    TaskStatus,
)
from bkr.server.search_redirects import indexed_searches, redirect_to_search, search_term
from bkr.server.util import absolute_url, url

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


def _redirect_to_recipes(message):
    response = flask_redirect(absolute_url("/recipes/"))
    response.set_cookie("tg_flash", message)
    return response


def _get_recipe_by_id(id):
    """Get recipe by id, reporting HTTP 404 if the recipe is not found"""
    try:
        return Recipe.by_id(id)
    except NoResultFound:
        raise NotFound404("Recipe not found")


@app.route("/recipes/<int:id>", methods=["GET"])
def get_recipe(id):
    """
    Provides detailed information about a recipe in JSON format.

    :param id: Recipe's id.
    """
    try:
        recipe = _get_recipe_by_id(id)
    except NotFound404:
        if request_wants_json():
            raise
        return _redirect_to_recipes("Invalid recipe id %s" % id)
    if identity.current.user and (recipe.is_finished() or recipe.status == TaskStatus.reserved):
        recipe.set_reviewed_state(identity.current.user, True)
    if request_wants_json():
        return jsonify(recipe.to_json(include_recipeset=True))
    return render_template(
        "recipe.html",
        title=recipe.t_id,
        recipe=recipe,
    )


def _record_activity(recipe, field, old, new, action="Changed"):
    recipe.record_activity(
        user=identity.current.user, service="HTTP", action=action, field=field, old=old, new=new
    )


@app.route("/recipes/<int:id>", methods=["PATCH"])
@auth_required
def update_recipe(id):
    """
    Updates the attributes of a recipe. The request must be
    :mimetype:`application/json`.

    :param id: Recipe's id.
    :jsonparam string whiteboard: Whiteboard of the recipe.
    :status 200: Recipe was updated.
    :status 400: Invalid data was given.
    """

    recipe = _get_recipe_by_id(id)
    if not recipe.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit recipe %s" % recipe.id)
    data = read_json_request(request)
    with convert_internal_errors():
        if "whiteboard" in data:
            new_whiteboard = data["whiteboard"]
            if new_whiteboard != recipe.whiteboard:
                _record_activity(recipe, "Whiteboard", recipe.whiteboard, new_whiteboard)
                recipe.whiteboard = new_whiteboard
        if "reviewed" in data:
            recipe.set_reviewed_state(identity.current.user, bool(data["reviewed"]))
    return jsonify(recipe.__json__())
