# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import MISSING, BaseModel, ConfigDict

from bkr.server.core.schemas import (
    AccessPolicyResponse,
    GroupSummaryResponse,
    ListQuery,
    ListResponse,
    RequestModel,
    ResponseModel,
    UserResponse,
)


class PoolOwningUserRequest(RequestModel):
    user_name: str


class PoolOwningGroupRequest(RequestModel):
    group_name: str


type PoolOwnerRequest = PoolOwningUserRequest | PoolOwningGroupRequest


class CreatePoolRequest(RequestModel):
    name: str
    description: str | None = None
    owner: PoolOwnerRequest | None = None


class UpdatePoolRequest(RequestModel):
    name: str | MISSING = MISSING
    description: str | MISSING | None = MISSING
    owner: PoolOwnerRequest | MISSING = MISSING


class AddPoolSystemRequest(RequestModel):
    fqdn: str


class PoolSystemQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fqdn: str


class PoolTypeaheadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | MISSING = MISSING


class PoolResponse(ResponseModel):
    id: int
    name: str
    description: str | None
    owner: UserResponse | GroupSummaryResponse | None
    access_policy: AccessPolicyResponse
    systems: list[str]
    can_edit: bool
    can_edit_policy: bool


class PoolTypeaheadEntry(ResponseModel):
    name: str
    tokens: list[str]


class PoolTypeaheadResponse(ResponseModel):
    data: list[PoolTypeaheadEntry]


PoolListQuery = ListQuery[Literal["id", "name", "owner.user_name", "owner.group_name"]]
PoolListResponse = ListResponse[PoolResponse]
