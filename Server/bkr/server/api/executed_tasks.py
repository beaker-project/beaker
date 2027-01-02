# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import isodate
from sqlalchemy import not_
from sqlalchemy.orm import joinedload, subqueryload

from bkr.server.model import (
    Job,
    Recipe,
    RecipeSet,
    RecipeTask,
    RecipeTaskResult,
    VirtResource,
)
from bkr.server.util import url


def format_time(time):
    if time is None:
        return None
    return isodate.datetime_isoformat(time.replace(microsecond=0, tzinfo=isodate.UTC))


def serialize_openstack_instance(resource):
    if not isinstance(resource, VirtResource):
        return None
    return {
        "id": str(resource.instance_id),
        "floating_ip": str(resource.floating_ip),
        "url": resource.href,
    }


def serialize_logs(logs):
    return [{"id": log.id, "path": log.combined_path, "href": url(log.href)} for log in logs]


def serialize_task_results(results):
    return [
        {
            "id": result.id,
            "label": result.display_label,
            "result": result.result,
            "score": int(result.score) if result.score is not None else None,
            "started_at": format_time(result.start_time),
            "logs": serialize_logs(result.logs),
        }
        for result in sorted(results, key=lambda result: result.id)
    ]


def _serialize_executed_task(recipe_task):
    recipe = recipe_task.recipe
    distro_tree = recipe.distro_tree
    watchdog = recipe_task.watchdog
    return {
        "id": recipe_task.id,
        "t_id": recipe_task.t_id,
        "recipe_id": recipe.id,
        "whiteboard": recipe.whiteboard,
        "name": recipe_task.name,
        "version": recipe_task.version,
        "task_id": recipe_task.task_id,
        "distro_tree_id": distro_tree.id if distro_tree else None,
        "distro": distro_tree.distro.name if distro_tree else None,
        "variant": distro_tree.variant if distro_tree else None,
        "arch": distro_tree.arch.arch if distro_tree else None,
        "system": recipe.resource.fqdn if recipe.resource else None,
        "system_type": recipe.resource.type if recipe.resource else None,
        "openstack_instance": serialize_openstack_instance(recipe.resource),
        "started_at": format_time(recipe_task.start_time),
        "finished_at": format_time(recipe_task.finish_time),
        "kill_time": format_time(watchdog.kill_time) if watchdog else None,
        "logs": serialize_logs(recipe_task.logs),
        "status": recipe_task.status,
        "result": recipe_task.result,
    }


def list_recipe_tasks(recipe, only_failed=False):
    """Return all tasks in the recipe with their results, in the order they run."""
    query = (
        RecipeTask.query.join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .filter(RecipeTask.recipe == recipe, not_(Job.is_deleted))
        .options(
            joinedload(RecipeTask.watchdog),
            subqueryload(RecipeTask.logs),
            subqueryload(RecipeTask.results).subqueryload(RecipeTaskResult.logs),
        )
        .order_by(RecipeTask.id)
    )
    if only_failed:
        query = query.filter(RecipeTask.is_failed())
    return {
        "entries": [
            dict(_serialize_executed_task(task), results=serialize_task_results(task.results))
            for task in query
        ]
    }
