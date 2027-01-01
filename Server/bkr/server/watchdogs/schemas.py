# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import AwareDatetime

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


class OpenStackInstanceResponse(ResponseModel):
    id: str
    floating_ip: str
    url: str | None


class WatchdogResponse(ResponseModel):
    id: int
    job_id: int
    recipe_id: int
    system: str | None
    system_type: Literal["system", "virt", "guest"] | None
    openstack_instance: OpenStackInstanceResponse | None
    lab_controller: str | None
    task: str | None
    task_id: int | None
    kill_time: AwareDatetime


WatchdogListQuery = ListQuery[
    Literal["id", "job_id", "recipe_id", "system", "lab_controller", "task", "kill_time"]
]
WatchdogListResponse = ListResponse[WatchdogResponse]
