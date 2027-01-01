# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import Field

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


class CreatePowerTypeRequest(RequestModel):
    name: str = Field(min_length=1, max_length=255)


class PowerTypeResponse(ResponseModel):
    id: int
    name: str


PowerTypeListQuery = ListQuery[Literal["id", "name"]]
PowerTypeListResponse = ListResponse[PowerTypeResponse]
