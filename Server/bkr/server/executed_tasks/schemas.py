# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import AwareDatetime, BeforeValidator

from bkr.server.core.schemas import (
    ListQuery,
    ListResponse,
    OpenStackInstanceResponse,
    ResponseModel,
)


def _split_ids(values: object) -> object:
    if isinstance(values, str):
        values = [values]
    if isinstance(values, list):
        return [id for value in values for id in str(value).split(",") if id]
    return values


Ids = Annotated[list[int], BeforeValidator(_split_ids)]


class ExecutedTaskListQuery(
    ListQuery[
        Literal[
            "id",
            "t_id",
            "recipe_id",
            "whiteboard",
            "name",
            "version",
            "distro",
            "osmajor",
            "variant",
            "arch",
            "system",
            "started_at",
            "finished_at",
            "status",
            "result",
        ]
    ]
):
    """The ids are separated by commas, or the parameter is repeated."""

    job_id: Ids = []
    distro_id: Ids = []
    distro_tree_id: Ids = []
    task_id: Ids = []
    recipe_task_id: Ids = []


class LogResponse(ResponseModel):
    id: int
    path: str
    href: str


class ExecutedTaskResponse(ResponseModel):
    id: int
    t_id: str
    recipe_id: int
    whiteboard: str | None
    name: str
    version: str | None
    task_id: int | None
    distro_tree_id: int | None
    distro: str | None
    variant: str | None
    arch: str | None
    system: str | None
    system_type: Literal["system", "virt", "guest"] | None
    openstack_instance: OpenStackInstanceResponse | None
    started_at: AwareDatetime | None
    finished_at: AwareDatetime | None
    kill_time: AwareDatetime | None
    logs: list[LogResponse]
    status: Literal[
        "New",
        "Processed",
        "Queued",
        "Scheduled",
        "Waiting",
        "Installing",
        "Running",
        "Reserved",
        "Completed",
        "Cancelled",
        "Aborted",
    ]
    result: Literal["New", "Pass", "Warn", "Fail", "Panic", "None", "Skip"]


ExecutedTaskListResponse = ListResponse[ExecutedTaskResponse]
