# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import os
import shutil

from flask import jsonify, request

from bkr.common.bexceptions import BX
from bkr.server.api.executed_tasks import list_executed_tasks
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.executed_tasks import render_executed_tasks_page
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    auth_required,
    request_wants_json,
)
from bkr.server.model import RecipeTask, Task
from bkr.server.tasks import service
from bkr.server.testinfo import ParserError, ParserWarning
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)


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
    except (BX, ValueError, ParserError, ParserWarning) as e:
        log.exception("Failed to import %s", filename)
        raise BadRequest400("Failed to import task: %s" % e)
    response = jsonify(task.to_dict())
    response.status_code = 201
    response.headers.add("Location", absolute_url("/tasks/%s" % task.id))
    return response


@app.route("/tasks/<int:task_id>/executed-tasks/", methods=["GET"])
def get_task_executed_tasks(task_id):
    task = service.get(session, task_id)
    return jsonify(list_executed_tasks(RecipeTask.task == task))


@app.route("/tasks/executed/", methods=["GET"], strict_slashes=False)
def get_executed_tasks():
    if request_wants_json():
        return jsonify(list_executed_tasks())
    return render_executed_tasks_page()
