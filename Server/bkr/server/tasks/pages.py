# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.flask_util import auth_required, html_page
from bkr.server.tasks import service
from bkr.server.tasks.api import to_details_response, to_list_response
from bkr.server.tasks.repository import TaskRepository
from bkr.server.tasks.schemas import TaskListQuery
from bkr.server.util import url


@html_page(app, "get_tasks")
@pages.validate()
def tasks_page(query: TaskListQuery):
    """Return the page with the task library."""
    query = query.with_default_page_size(20)
    page = TaskRepository(session).list_valid(query)
    return render_template(
        "backgrid.html",
        title="Tasks Library",
        grid_collection_type="TaskLibrary",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/tasks"),
        grid_view_type="TasksView",
    )


@html_page(app, "get_task")
def task_page(task_id: int):
    """Return the page of one task."""
    task = to_details_response(service.get(session, task_id), identity.current.user)
    return render_template(
        "task.html",
        task=task.model_dump(mode="json"),
        task_url=url("/tasks/%s" % task.id),
    )


@app.route("/tasks/new", methods=["GET"])
@auth_required
def new_task_page():
    return render_template(
        "task_upload.html",
        title="New Task",
    )
