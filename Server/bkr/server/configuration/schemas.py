# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import AwareDatetime

from bkr.server.core.schemas import (
    ListQuery,
    ListResponse,
    RequestModel,
    RequestTime,
    ResponseModel,
)


class CreateSettingValueRequest(RequestModel):
    value: int | str | None
    valid_from_at: RequestTime | None = None


class SettingValueResponse(ResponseModel):
    id: int
    value: int | str | None
    valid_from_at: AwareDatetime
    modified_at: AwareDatetime
    user: str


class SettingResponse(ResponseModel):
    name: str
    description: str | None
    numeric: bool
    readonly: bool
    current_value: int | str | None
    next_value: SettingValueResponse | None


SettingListQuery = ListQuery[Literal["name", "description", "numeric", "readonly"]]
SettingListResponse = ListResponse[SettingResponse]
SettingValueListQuery = ListQuery[Literal["value", "valid_from_at", "modified_at"]]
SettingValueListResponse = ListResponse[SettingValueResponse]
