# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import six
from flask import jsonify, request
from sqlalchemy import not_
from sqlalchemy.orm import contains_eager, joinedload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.executed_tasks import list_recipe_tasks
from bkr.server.api.watchdogs import serialize_openstack_instance
from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    auth_required,
    convert_internal_errors,
    json_collection,
    request_wants_json,
    stringbool,
)
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    Job,
    Recipe,
    RecipeResource,
    RecipeSet,
    System,
)


def serialize_task_counts(obj):
    """Return the numbers for the progress bar of a job, recipe set or recipe."""
    return {
        'total': obj.ttasks or 0,
        'none': obj.ntasks or 0,
        'pass': obj.ptasks or 0,
        'warn': obj.wtasks or 0,
        'fail': obj.ftasks or 0,
        'panic': obj.ktasks or 0,
    }


def _serialize_recipe(recipe):
    distro_tree = recipe.distro_tree
    resource = recipe.resource
    return {
        'id': recipe.id,
        't_id': recipe.t_id,
        'recipeset_id': recipe.recipeset.id,
        'whiteboard': recipe.whiteboard,
        'arch': recipe.arch.arch if recipe.arch else None,
        'system': resource.fqdn if resource else None,
        'system_type': resource.type if resource else None,
        'openstack_instance': serialize_openstack_instance(resource),
        'distro_tree_id': distro_tree.id if distro_tree else None,
        'distro_tree': six.text_type(distro_tree) if distro_tree else None,
        'task_counts': serialize_task_counts(recipe),
        'is_dirty': recipe.is_dirty,
        'status': recipe.status,
        'result': recipe.result,
    }


def list_recipes(*criteria):
    """Return one page of the recipes which match all the criteria.

    Guest recipes and recipes in deleted jobs are left out.
    """
    query = (
        Recipe.query
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .outerjoin(Recipe.distro_tree)
        .outerjoin(DistroTree.arch)
        .outerjoin(DistroTree.distro)
        .outerjoin(Recipe.resource)
        .filter(Recipe.type == u'machine_recipe', not_(Job.is_deleted), *criteria)
        .options(
            contains_eager(Recipe.recipeset),
            contains_eager(Recipe.recipeset, RecipeSet.job),
            contains_eager(Recipe.distro_tree),
            contains_eager(Recipe.distro_tree, DistroTree.arch),
            contains_eager(Recipe.distro_tree, DistroTree.distro),
            contains_eager(Recipe.resource),
            joinedload(Recipe.installation),
        )
        .order_by(Recipe.id.desc())
    )
    result = json_collection(query, columns={
        'id': Recipe.id,
        'whiteboard': Recipe.whiteboard,
        'arch': Arch.arch,
        'system': RecipeResource.fqdn,
        'distro': Distro.name,
        'status': Recipe.status,
        'result': Recipe.result,
    }, default_page_size=50)
    result['entries'] = [_serialize_recipe(recipe) for recipe in result['entries']]
    return result


def _serialize_possible_system(system):
    return {
        'id': system.id,
        'fqdn': system.fqdn,
        'loaned_to': system.loaned.user_name if system.loaned else None,
        'user': system.user.user_name if system.user else None,
        'user_email': system.user.email_address if system.user else None,
    }


def list_possible_systems(recipe):
    """Return one page of the systems which the recipe can run on."""
    query = (
        System.query
        .filter(System.queued_recipes.any(Recipe.id == recipe.id))
        .options(joinedload(System.loaned), joinedload(System.user))
        .order_by(System.fqdn)
    )
    result = json_collection(query)
    result['entries'] = [_serialize_possible_system(system) for system in result['entries']]
    return result


@app.route('/recipes/', methods=['GET'], strict_slashes=False)
def get_recipes():
    if six.PY3 or request_wants_json():
        return jsonify(list_recipes())
    from bkr.server.recipes import render_recipes_page
    return render_recipes_page()


@app.route('/recipes/mine', methods=['GET'])
@auth_required
def get_my_recipes():
    criteria = Job.owner == identity.current.user
    if six.PY3 or request_wants_json():
        return jsonify(list_recipes(criteria))
    from bkr.server.recipes import render_recipes_page
    return render_recipes_page(criteria)


@app.route('/recipes/systems', methods=['GET'])
def get_possible_systems():
    try:
        recipe = Recipe.by_id(request.args.get('recipe_id', type=int))
    except NoResultFound:
        raise BadRequest400('Recipe not found')
    if six.PY3 or request_wants_json():
        return jsonify(list_possible_systems(recipe))
    from bkr.server.recipes import render_possible_systems_page
    return render_possible_systems_page(recipe)


@app.route('/recipes/<int:id>/tasks/', methods=['GET'])
def get_recipe_tasks(id):
    try:
        recipe = Recipe.by_id(id)
    except NoResultFound:
        raise NotFound404('Recipe not found')
    with convert_internal_errors():
        only_failed = stringbool(request.args.get('only_failed', 'false'))
    return jsonify(list_recipe_tasks(recipe, only_failed))
