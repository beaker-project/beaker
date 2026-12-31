# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import MISSING, Field

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


class CreateRetentionTagRequest(RequestModel):
    tag: str = Field(max_length=20, pattern=r"^[a-zA-Z0-9:._-]+$")
    default: bool = False
    expire_in_days: int = Field(default=0, ge=0, le=2**31 - 1)
    needs_product: bool = False


class UpdateRetentionTagRequest(RequestModel):
    tag: str | MISSING = Field(default=MISSING, max_length=20, pattern=r"^[a-zA-Z0-9:._-]+$")
    default: bool | MISSING = MISSING
    expire_in_days: int | MISSING = Field(default=MISSING, ge=0, le=2**31 - 1)
    needs_product: bool | MISSING = MISSING


class RetentionTagResponse(ResponseModel):
    tag: str
    default: bool
    expire_in_days: int
    needs_product: bool


RetentionTagListQuery = ListQuery[Literal["tag", "default", "expire_in_days", "needs_product"]]
RetentionTagListResponse = ListResponse[RetentionTagResponse]
