# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
from sqlalchemy import not_
from sqlalchemy.orm import contains_eager

from bkr.server.flask_util import json_collection
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    Job,
    OSMajor,
    OSVersion,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
)


def format_time(time):
    if time is None:
        return None
    return isodate.datetime_isoformat(time.replace(microsecond=0, tzinfo=isodate.UTC))


def _serialize_executed_task(recipe_task):
    recipe = recipe_task.recipe
    distro_tree = recipe.distro_tree
    return {
        'id': recipe_task.id,
        't_id': recipe_task.t_id,
        'recipe_id': recipe.id,
        'whiteboard': recipe.whiteboard,
        'name': recipe_task.name,
        'version': recipe_task.version,
        'task_id': recipe_task.task_id,
        'distro_tree_id': distro_tree.id if distro_tree else None,
        'distro': distro_tree.distro.name if distro_tree else None,
        'variant': distro_tree.variant if distro_tree else None,
        'arch': distro_tree.arch.arch if distro_tree else None,
        'system': recipe.resource.fqdn if recipe.resource else None,
        'system_type': recipe.resource.type if recipe.resource else None,
        'started_at': format_time(recipe_task.start_time),
        'finished_at': format_time(recipe_task.finish_time),
        'status': recipe_task.status,
        'result': recipe_task.result,
    }


def list_executed_tasks(criterion):
    """Return one page of the tasks in recipes which match the criterion."""
    query = (
        RecipeTask.query
        .join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .outerjoin(Recipe.distro_tree)
        .outerjoin(DistroTree.arch)
        .outerjoin(DistroTree.distro)
        .outerjoin(Distro.osversion)
        .outerjoin(OSVersion.osmajor)
        .outerjoin(Recipe.resource)
        .filter(criterion)
        .filter(not_(Job.is_deleted))
        .options(
            contains_eager(RecipeTask.recipe),
            contains_eager(RecipeTask.recipe, Recipe.distro_tree),
            contains_eager(RecipeTask.recipe, Recipe.distro_tree, DistroTree.arch),
            contains_eager(RecipeTask.recipe, Recipe.distro_tree, DistroTree.distro),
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
        'distro': Distro.name,
        'osmajor': OSMajor.osmajor,
        'variant': DistroTree.variant,
        'arch': Arch.arch,
        'system': RecipeResource.fqdn,
        'started_at': RecipeTask.start_time,
        'finished_at': RecipeTask.finish_time,
        'status': RecipeTask.status,
        'result': RecipeTask.result,
    }, extra_sort_columns={'t_id': RecipeTask.id}, skip_count=True)
    result['entries'] = [_serialize_executed_task(task) for task in result['entries']]
    return result
