# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import isodate
from flask import request
from sqlalchemy import and_, not_, select
from sqlalchemy.orm import contains_eager, joinedload, subqueryload

from bkr.server.database import session
from bkr.server.flask_util import convert_internal_errors, json_collection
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
    RecipeTaskResult,
    VirtResource,
)
from bkr.server.util import url

ID_FILTERS = {
    "distro_id": Distro.id,
    "distro_tree_id": DistroTree.id,
    "job_id": Job.id,
    "recipe_task_id": RecipeTask.id,
    "task_id": RecipeTask.task_id,
}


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


def get_id_filters():
    """Return the ids to filter by, from query parameters like job_id=1,2."""
    filters = {}
    with convert_internal_errors():
        for name in ID_FILTERS:
            ids = [int(value) for value in ",".join(request.args.getlist(name)).split(",") if value]
            if ids:
                filters[name] = ids
    return filters


def list_executed_tasks(*criteria):
    """Return one page of the tasks in recipes which match all the criteria."""
    ids_match = [ID_FILTERS[name].in_(ids) for name, ids in get_id_filters().items()]
    query = (
        RecipeTask.query.join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(RecipeSet.job)
        .outerjoin(Recipe.distro_tree)
        .outerjoin(DistroTree.arch)
        .outerjoin(DistroTree.distro)
        .outerjoin(Distro.osversion)
        .outerjoin(OSVersion.osmajor)
        .outerjoin(Recipe.resource)
        .filter(and_(not_(Job.is_deleted), *(list(criteria) + ids_match)))
        .options(
            contains_eager(RecipeTask.recipe).options(
                contains_eager(Recipe.distro_tree).options(
                    contains_eager(DistroTree.arch), contains_eager(DistroTree.distro)
                ),
                contains_eager(Recipe.resource),
            ),
            joinedload(RecipeTask.logs),
            joinedload(RecipeTask.watchdog),
        )
        .order_by(RecipeTask.id.desc())
    )
    id_query = None
    if not criteria and not ids_match:
        job_deleted = (
            select(Job.deleted)
            .join(Job.recipesets)
            .join(RecipeSet.recipes)
            .where(Recipe.id == RecipeTask.recipe_id)
            .scalar_subquery()
        )
        id_query = (
            session.query(RecipeTask.id)
            .filter(job_deleted.is_(None))
            .order_by(RecipeTask.id.desc())
        )
    result = json_collection(
        query,
        columns={
            "id": RecipeTask.id,
            "recipe_id": Recipe.id,
            "whiteboard": Recipe.whiteboard,
            "name": RecipeTask.name,
            "version": RecipeTask.version,
            "distro": Distro.name,
            "osmajor": OSMajor.osmajor,
            "variant": DistroTree.variant,
            "arch": Arch.arch,
            "system": RecipeResource.fqdn,
            "started_at": RecipeTask.start_time,
            "finished_at": RecipeTask.finish_time,
            "status": RecipeTask.status,
            "result": RecipeTask.result,
        },
        extra_sort_columns={"t_id": RecipeTask.id},
        skip_count=True,
        id_query=id_query,
    )
    result["entries"] = [_serialize_executed_task(task) for task in result["entries"]]
    return result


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
