# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.distro_trees.repository import DistroTreeRepository
from bkr.server.distros.queries import get_distro
from bkr.server.executed_tasks import queries
from bkr.server.executed_tasks.queries import ExecutedTask
from bkr.server.executed_tasks.schemas import (
    ExecutedTaskListQuery,
    ExecutedTaskListResponse,
    ExecutedTaskResponse,
)
from bkr.server.flask_util import NotFound404
from bkr.server.tasks import service


def to_list_response(
    page: Page[ExecutedTask], query: ExecutedTaskListQuery
) -> ExecutedTaskListResponse:
    """Return the page as a response body."""
    entries = [
        ExecutedTaskResponse.model_validate(task, from_attributes=True) for task in page.entries
    ]
    return ExecutedTaskListResponse.from_page(entries, page, query)


@app.route("/tasks/executed/", methods=["GET"], strict_slashes=False)
@api.validate(resp=ApiResponse(HTTP_200=ExecutedTaskListResponse))
def get_executed_tasks(query: ExecutedTaskListQuery) -> ExecutedTaskListResponse:
    return to_list_response(queries.list_all(session, query), query)


@app.route("/tasks/<int:task_id>/executed-tasks/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ExecutedTaskListResponse, errors=(404,)))
def get_task_executed_tasks(task_id: int, query: ExecutedTaskListQuery) -> ExecutedTaskListResponse:
    service.get(session, task_id)
    return to_list_response(queries.list_of_task(session, query, task_id), query)


@app.route("/distros/<int:distro_id>/executed-tasks/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ExecutedTaskListResponse, errors=(404,)))
def get_distro_executed_tasks(
    distro_id: int, query: ExecutedTaskListQuery
) -> ExecutedTaskListResponse:
    get_distro(session, distro_id)
    return to_list_response(queries.list_of_distro(session, query, distro_id), query)


@app.route("/distrotrees/<int:distro_tree_id>/executed-tasks/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ExecutedTaskListResponse, errors=(404,)))
def get_distro_tree_executed_tasks(
    distro_tree_id: int, query: ExecutedTaskListQuery
) -> ExecutedTaskListResponse:
    if DistroTreeRepository(session).get(distro_tree_id) is None:
        raise NotFound404("No such distro tree %s" % distro_tree_id)
    return to_list_response(queries.list_of_distro_tree(session, query, distro_tree_id), query)
