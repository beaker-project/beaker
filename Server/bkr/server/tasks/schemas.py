# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import AwareDatetime

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


class UpdateTaskRequest(RequestModel):
    disabled: Literal[True]


class TaskSummaryResponse(ResponseModel):
    id: int
    name: str
    rpm: str
    path: str
    description: str
    avg_time: int
    destructive: bool | None
    nda: bool | None
    creation_date: AwareDatetime
    update_date: AwareDatetime
    uploader_id: int | None
    owner: str
    version: str
    license: str
    priority: str | None
    valid: bool


class TaskUploaderResponse(ResponseModel):
    user_name: str
    display_name: str | None
    email_address: str | None
    disabled: bool
    removed: AwareDatetime | None


class TaskResponse(ResponseModel):
    id: int
    name: str
    rpm: str
    path: str
    description: str
    repo: Literal["None"] = "None"
    max_time: int
    expected_time: str
    destructive: bool | None
    nda: bool | None
    creation_date: AwareDatetime
    update_date: AwareDatetime
    owner: str
    uploader: str | None
    uploading_user: TaskUploaderResponse | None
    version: str
    license: str
    priority: str | None
    valid: bool
    types: list[str]
    excluded_osmajor: list[str]
    exclusive_osmajor: list[str]
    excluded_arch: list[str]
    exclusive_arch: list[str]
    runfor: list[str]
    required: list[str]
    bugzillas: list[str]
    needs: list[str]


class TaskDetailsResponse(TaskResponse):
    can_disable: bool


TaskListQuery = ListQuery[Literal["id", "name", "description", "version"]]
TaskListResponse = ListResponse[TaskSummaryResponse]
