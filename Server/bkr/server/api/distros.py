# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
import six
from flask import jsonify, request
from sqlalchemy import not_
from sqlalchemy.orm import contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    auth_required,
    json_collection,
    read_json_request,
    request_wants_json,
)
from bkr.server.model import (
    Arch,
    Distro,
    DistroTag,
    DistroTree,
    Job,
    OSMajor,
    OSVersion,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
)


def _format_time(time):
    if time is None:
        return None
    return isodate.datetime_isoformat(time.replace(microsecond=0, tzinfo=isodate.UTC))


def _serialize_distro(distro):
    return {
        'id': distro.id,
        'name': distro.name,
        'osmajor': distro.osversion.osmajor.osmajor,
        'osminor': distro.osversion.osminor,
        'created_at': _format_time(distro.date_created),
        'tags': sorted(distro.tags),
    }


def _serialize_distro_tree(distro_tree):
    return {
        'id': distro_tree.id,
        'variant': distro_tree.variant,
        'arch': distro_tree.arch.arch,
        'lab_controllers': sorted(set(
            assoc.lab_controller.fqdn for assoc in distro_tree.lab_controller_assocs)),
    }


def _serialize_executed_task(recipe_task):
    recipe = recipe_task.recipe
    return {
        'id': recipe_task.id,
        't_id': recipe_task.t_id,
        'recipe_id': recipe.id,
        'whiteboard': recipe.whiteboard,
        'name': recipe_task.name,
        'version': recipe_task.version,
        'task_id': recipe_task.task_id,
        'distro_tree_id': recipe.distro_tree.id,
        'variant': recipe.distro_tree.variant,
        'arch': recipe.distro_tree.arch.arch,
        'system': recipe.resource.fqdn if recipe.resource else None,
        'system_type': recipe.resource.type if recipe.resource else None,
        'started_at': _format_time(recipe_task.start_time),
        'finished_at': _format_time(recipe_task.finish_time),
        'status': recipe_task.status,
        'result': recipe_task.result,
    }


def list_distros():
    """Return one page of distros, filtered and sorted by the query string.

    Distros which have no tree in any lab are left out.
    """
    query = (
        Distro.query
        .join(Distro.osversion)
        .join(OSVersion.osmajor)
        .filter(Distro.trees.any(DistroTree.lab_controller_assocs.any()))
        .options(
            contains_eager(Distro.osversion),
            contains_eager(Distro.osversion, OSVersion.osmajor),
            subqueryload(Distro._tags),
        )
        .order_by(Distro.date_created.desc(), Distro.id.desc())
    )
    result = json_collection(query, columns={
        'id': Distro.id,
        'name': Distro.name,
        'osmajor': OSMajor.osmajor,
        'osminor': OSVersion.osminor,
        'created_at': Distro.date_created,
        'tags': (Distro._tags, DistroTag.tag),
    })
    result['entries'] = [_serialize_distro(distro) for distro in result['entries']]
    return result


@app.route('/distros/', methods=['GET'], strict_slashes=False)
def get_distros():
    if six.PY3 or request_wants_json():
        return jsonify(list_distros())
    from bkr.server.distros import render_distros_page
    return render_distros_page()


def _get_distro(distro_id):
    try:
        return Distro.by_id(distro_id)
    except NoResultFound:
        raise NotFound404(u'No such distro %s' % distro_id)


def _get_distro_to_tag(distro_id):
    if not can_tag_distros():
        raise Forbidden403(u'You do not have permission to tag distros')
    return _get_distro(distro_id)


def can_tag_distros():
    user = identity.current.user
    return user is not None and user.has_permission(u'tag_distro')


def describe_distro(distro):
    """Return the distro with all its trees."""
    return dict(_serialize_distro(distro),
                trees=[_serialize_distro_tree(tree) for tree in distro.trees])


@app.route('/distros/<int:distro_id>', methods=['GET'])
def get_distro(distro_id):
    distro = _get_distro(distro_id)
    if six.PY3 or request_wants_json():
        return jsonify(describe_distro(distro))
    from bkr.server.distros import render_distro_page
    return render_distro_page(distro)


@app.route('/distros/<int:distro_id>/tags/', methods=['POST'])
@auth_required
def add_distro_tag(distro_id):
    distro = _get_distro_to_tag(distro_id)
    tag = read_json_request(request).get('tag')
    if not isinstance(tag, six.string_types) or not tag.strip():
        raise BadRequest400(u'Missing tag')
    distro_tag = DistroTag.lazy_create(tag=tag.strip())
    if distro_tag not in distro._tags:
        distro._tags.append(distro_tag)
        distro.record_activity(user=identity.current.user, service=u'HTTP',
                               action=u'Added', field=u'Tag', new=distro_tag.tag)
    return '', 204


@app.route('/distros/<int:distro_id>/tags/<tag>', methods=['DELETE'])
@auth_required
def remove_distro_tag(distro_id, tag):
    distro = _get_distro_to_tag(distro_id)
    if tag not in distro.tags:
        raise NotFound404(u'Distro %s has no tag %s' % (distro.name, tag))
    distro.tags.remove(tag)
    distro.record_activity(user=identity.current.user, service=u'HTTP',
                           action=u'Removed', field=u'Tag', old=tag)
    return '', 204


@app.route('/distros/<int:distro_id>/executed-tasks/', methods=['GET'])
def get_distro_executed_tasks(distro_id):
    distro = _get_distro(distro_id)
    query = (
        RecipeTask.query
        .join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .join(Recipe.distro_tree)
        .join(DistroTree.arch)
        .outerjoin(Recipe.resource)
        .filter(DistroTree.distro == distro)
        .filter(not_(Job.is_deleted))
        .options(
            contains_eager(RecipeTask.recipe),
            contains_eager(RecipeTask.recipe, Recipe.distro_tree),
            contains_eager(RecipeTask.recipe, Recipe.distro_tree, DistroTree.arch),
            contains_eager(RecipeTask.recipe, Recipe.resource),
        )
        .order_by(RecipeTask.id.desc())
    )
    result = json_collection(query, columns={
        'id': RecipeTask.id,
        'recipe_id': Recipe.id,
        'whiteboard': Recipe.whiteboard,
        'name': RecipeTask.name,
        'version': RecipeTask.version,
        'variant': DistroTree.variant,
        'arch': Arch.arch,
        'system': RecipeResource.fqdn,
        'started_at': RecipeTask.start_time,
        'finished_at': RecipeTask.finish_time,
        'status': RecipeTask.status,
        'result': RecipeTask.result,
    }, extra_sort_columns={'t_id': RecipeTask.id}, skip_count=True)
    result['entries'] = [_serialize_executed_task(task) for task in result['entries']]
    return jsonify(result)
