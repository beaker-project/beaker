# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import MISSING, Field

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


class CreateKeyTypeRequest(RequestModel):
    key_name: str = Field(max_length=50, pattern=r"^[a-zA-Z0-9:._-]+$")
    numeric: bool = False


class UpdateKeyTypeRequest(RequestModel):
    key_name: str | MISSING = Field(default=MISSING, max_length=50, pattern=r"^[a-zA-Z0-9:._-]+$")
    numeric: bool | MISSING = MISSING


class KeyTypeResponse(ResponseModel):
    key_name: str
    numeric: bool


KeyTypeListQuery = ListQuery[Literal["key_name", "numeric"]]
KeyTypeListResponse = ListResponse[KeyTypeResponse]
