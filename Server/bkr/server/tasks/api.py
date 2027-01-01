# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from flask import redirect

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.model import Task, User
from bkr.server.tasks import service
from bkr.server.tasks.repository import TaskRepository
from bkr.server.tasks.schemas import (
    TaskDetailsResponse,
    TaskListQuery,
    TaskListResponse,
    TaskResponse,
    TaskSummaryResponse,
    TaskUploaderResponse,
    UpdateTaskRequest,
)
from bkr.server.util import absolute_url


def _to_summary_response(task: Task) -> TaskSummaryResponse:
    return TaskSummaryResponse(
        id=task.id,
        name=task.name,
        rpm=task.rpm,
        path=task.path,
        description=task.description,
        avg_time=task.avg_time,
        destructive=task.destructive,
        nda=task.nda,
        creation_date=task.creation_date.replace(tzinfo=UTC),
        update_date=task.update_date.replace(tzinfo=UTC),
        uploader_id=task.uploader_id,
        owner=task.owner,
        version=task.version,
        license=task.license,
        priority=task.priority,
        valid=task.valid,
    )


def to_list_response(page: Page[Task], query: TaskListQuery) -> TaskListResponse:
    """Return the page as a response body."""
    return TaskListResponse.from_page(
        [_to_summary_response(task) for task in page.entries], page, query
    )


def _to_uploader_response(user: User) -> TaskUploaderResponse:
    return TaskUploaderResponse(
        user_name=user.user_name,
        display_name=user.display_name,
        email_address=user.email_address,
        disabled=user.disabled,
        removed=user.removed and user.removed.replace(tzinfo=UTC),
    )


def _to_response(task: Task) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        name=task.name,
        rpm=task.rpm,
        path=task.path,
        description=task.description,
        max_time=task.avg_time,
        expected_time=task.expected_time(),
        destructive=task.destructive,
        nda=task.nda,
        creation_date=task.creation_date.replace(tzinfo=UTC),
        update_date=task.update_date.replace(tzinfo=UTC),
        owner=task.owner,
        uploader=task.uploader and task.uploader.user_name,
        uploading_user=task.uploader and _to_uploader_response(task.uploader),
        version=task.version,
        license=task.license,
        priority=task.priority,
        valid=task.valid,
        types=[type.type for type in task.types],
        excluded_osmajor=[osmajor.osmajor for osmajor in task.excluded_osmajors],
        exclusive_osmajor=[osmajor.osmajor for osmajor in task.exclusive_osmajors],
        excluded_arch=[arch.arch for arch in task.excluded_arches],
        exclusive_arch=[arch.arch for arch in task.exclusive_arches],
        runfor=[package.package for package in task.runfor],
        required=[package.package for package in task.required],
        bugzillas=[str(bug.bugzilla_id) for bug in task.bugzillas],
        needs=[str(need.property) for need in task.needs],
    )


def to_details_response(task: Task, user: User | None) -> TaskDetailsResponse:
    """Return the task as a response body for this user."""
    return TaskDetailsResponse(
        **dict(_to_response(task)), can_disable=user is not None and user.is_admin()
    )


@app.route("/tasks", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=TaskListResponse))
def get_tasks(query: TaskListQuery) -> TaskListResponse:
    return to_list_response(TaskRepository(session).list_valid(query), query)


@app.route("/tasks/<int:task_id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=TaskDetailsResponse, errors=(404,)))
def get_task(task_id: int) -> TaskDetailsResponse:
    return to_details_response(service.get(session, task_id), identity.current.user)


@app.route("/tasks/<int:task_id>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=TaskResponse, errors=(401, 403, 404, 415)))
def update_task(task_id: int, json: UpdateTaskRequest) -> TaskResponse:
    """Disable a task."""
    return _to_response(service.disable(session, task_id))


@app.route("/tasks/<path:name>", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_302", errors=(404,)))
def get_task_by_name(name: str):
    task = service.get_by_name(session, "/" + name.strip("/"))
    return redirect(absolute_url("/tasks/%s" % task.id))
