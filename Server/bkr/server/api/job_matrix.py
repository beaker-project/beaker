# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify, request
from sqlalchemy import func, not_

from bkr.server.app import app
from bkr.server.database import session
from bkr.server.flask_util import BadRequest400
from bkr.server.model import Arch, DistroTree, Job, Recipe, RecipeSet, RecipeTask

_MAX_WHITEBOARDS = 50


def _get_job_ids_param():
    try:
        return [int(job_id) for job_id in request.args.getlist("job_id")]
    except ValueError:
        raise BadRequest400("job_id must be an integer")


def _get_waived_param():
    waived = request.args.get("waived")
    if waived not in (None, "true", "false"):
        raise BadRequest400("waived must be true or false")
    return None if waived is None else waived == "true"


def _count_results(job_ids, waived):
    if not job_ids:
        return []
    columns = (RecipeTask.name, Arch.arch, Arch.id, Recipe.whiteboard, RecipeTask.result)
    query = (
        session.query(*(columns + (func.count(RecipeTask.id),)))
        .select_from(RecipeTask)
        .join(RecipeTask.recipe)
        .join(Recipe.recipeset)
        .join(Recipe.distro_tree)
        .join(DistroTree.arch)
        .filter(RecipeSet.job_id.in_(job_ids))
        .group_by(*columns)
        .order_by(RecipeTask.name, Arch.arch, Recipe.whiteboard)
    )
    if waived is not None:
        query = query.filter(RecipeSet.waived == waived)
    entries = {}
    ordered = []
    for task, arch, arch_id, whiteboard, result, count in query:
        key = (task, arch_id, whiteboard)
        if key not in entries:
            entries[key] = {
                "task": task,
                "arch": arch,
                "arch_id": arch_id,
                "whiteboard": whiteboard,
                "results": {},
            }
            ordered.append(entries[key])
        entries[key]["results"][result.value] = count
    return ordered


def list_job_whiteboards(q=None):
    """Return the whiteboards of the newest jobs, optionally only those containing q."""
    query = (
        session.query(Job.whiteboard)
        .filter(not_(Job.is_deleted), Job.whiteboard != None)  # noqa: E711
        .group_by(Job.whiteboard)
        .order_by(func.max(Job.id).desc())
    )
    if q:
        query = query.filter(Job.whiteboard.like("%%%s%%" % q))
    return {
        "entries": [{"whiteboard": whiteboard} for (whiteboard,) in query.limit(_MAX_WHITEBOARDS)]
    }


@app.route("/job-whiteboards", methods=["GET"])
def get_job_whiteboards():
    return jsonify(list_job_whiteboards(request.args.get("q")))


@app.route("/job-matrix", methods=["GET"])
def get_job_matrix():
    job_ids = _get_job_ids_param()
    whiteboards = request.args.getlist("whiteboard")
    waived = _get_waived_param()
    if bool(job_ids) == bool(whiteboards):
        raise BadRequest400("Either job_id or whiteboard is required")
    query = session.query(Job.id).filter(not_(Job.is_deleted)).order_by(Job.id.desc())
    if whiteboards:
        query = query.filter(Job.whiteboard.in_(whiteboards))
        job_count = query.order_by(None).count()
        query = query.limit(Job.max_by_whiteboard)
        job_ids = [job_id for (job_id,) in query]
    else:
        job_ids = [job_id for (job_id,) in query.filter(Job.id.in_(job_ids))]
        job_count = len(job_ids)
    return jsonify(
        {
            "job_ids": sorted(job_ids),
            "job_count": job_count,
            "entries": _count_results(job_ids, waived),
        }
    )
