# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import os
import shutil

import rpm
from flask import jsonify, redirect, request

from bkr.common.bexceptions import BX
from bkr.server import identity
from bkr.server.api.executed_tasks import list_executed_tasks
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    NotFound404,
    admin_auth_required,
    auth_required,
    convert_internal_errors,
    json_collection,
    read_json_request,
    request_wants_json,
)
from bkr.server.model import Arch, OSMajor, RecipeTask, Task, TaskType
from bkr.server.testinfo import ParserError, ParserWarning
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)


@app.route("/tasks", methods=["GET"])
def get_tasks():
    """
    Returns a pageable JSON collection of the task library in Beaker.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the task.
    ``name``
        Name of the task.
    ``description``
        The description of the task provided in the loaded RPM.
    ``version``
        Version of the task provided in the loaded RPM.
    ``type``
        Type of the task, derived from the ``Type`` field in the task metadata.
    ``excluded_arch``
        Arch for which the task is excluded from. Tasks
        are applicable to all arches by default, unless specified
        otherwise in the ``Architectures`` field of the task metadata.
    ``excluded_osmajor``
        OS major version for which the task is excluded from.
        Tasks are applicable to all OS major versions by default,
        unless otherwise specified in the ``Releases`` field of
        the task metadata.
    """
    query = Task.query.filter(Task.valid == True).order_by(Task.name)
    json_result = json_collection(
        query,
        columns={
            "id": Task.id,
            "name": Task.name,
            "description": Task.description,
            "version": Task.version,
            "type": (Task.types, TaskType.type),
            "excluded_arch": (Task.excluded_arches, Arch.arch),
            "excluded_osmajor": (Task.excluded_osmajors, OSMajor.osmajor),
        },
        partial_columns=[Task.name],
    )

    if request_wants_json():
        return jsonify(json_result)
    from bkr.server.tasks import render_tasks_page

    return render_tasks_page(json_result)


@app.route("/tasks", methods=["POST"])
@auth_required
def upload_task():
    """Add the task from the uploaded RPM, or update it if it is in the library already."""
    upload = request.files.get("task_rpm")
    if not upload or not upload.filename:
        raise BadRequest400("No task RPM specified")
    filename = upload.filename
    if "/" in filename:
        raise BadRequest400("Task RPM name must not contain slashes")
    if len(filename) > 255:
        raise BadRequest400("Task RPM name should be <= 255 characters")
    if os.path.exists(Task.get_rpm_path(filename)):
        raise Conflict409("Failed to import because we already have %s" % filename)
    try:
        task = Task.update_task(filename, lambda f: shutil.copyfileobj(upload.stream, f))
    except (BX, ValueError, rpm.error, ParserError, ParserWarning) as e:
        log.exception("Failed to import %s", filename)
        raise BadRequest400("Failed to import task: %s" % e)
    response = jsonify(task.to_dict())
    response.status_code = 201
    response.headers.add("Location", absolute_url("/tasks/%s" % task.id))
    return response


def _get_task(task_id):
    try:
        return Task.by_id(task_id)
    except DatabaseLookupError:
        raise NotFound404("No such task with ID: %s" % task_id)


@app.route("/tasks/<int:task_id>", methods=["GET"])
def get_task(task_id):
    user = identity.current.user
    task = dict(
        _get_task(task_id).to_dict(),
        can_disable=bool(user and user.is_admin()),
    )
    if request_wants_json():
        return jsonify(task)
    from bkr.server.tasks import render_task_page

    return render_task_page(task)


@app.route("/tasks/<int:task_id>/executed-tasks/", methods=["GET"])
def get_task_executed_tasks(task_id):
    task = _get_task(task_id)
    return jsonify(list_executed_tasks(RecipeTask.task == task))


@app.route("/tasks/<int:task_id>", methods=["PATCH"])
@admin_auth_required
def update_task(task_id):
    """
    Updates a task - only handles disabling at this time.

    :param task_id: The task id to update/disable
    :jsonparam bool disabled: Whether the task should be disabled.
    :status 200: Task was successfully updated/disabled
    :status 404: Task was not found (to be disabled)
    """
    task = _get_task(task_id)
    data = read_json_request(request)

    if data:
        with convert_internal_errors():
            if data.get("disabled", False) and task.valid:
                task.disable()

    response = jsonify(task.to_dict())

    return response


@app.route("/tasks/executed/", methods=["GET"], strict_slashes=False)
def get_executed_tasks():
    if request_wants_json():
        return jsonify(list_executed_tasks())
    from bkr.server.tasks import render_executed_tasks_page

    return render_executed_tasks_page()


@app.route("/tasks/<path:name>", methods=["GET"])
@app.route("/tasks//<path:name>", methods=["GET"])
def get_task_by_name(name):
    try:
        task = Task.by_name("/" + name.strip("/"))
    except DatabaseLookupError as e:
        raise NotFound404(str(e))
    return redirect(absolute_url("/tasks/%s" % task.id))
