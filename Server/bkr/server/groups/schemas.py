# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import MISSING, BaseModel, ConfigDict

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel

MembershipType = Literal["normal", "ldap", "inverted"]


class CreateGroupRequest(RequestModel):
    group_name: str
    display_name: str
    description: str | None = None
    root_password: str | None = None
    membership_type: MembershipType = "normal"
    ldap: bool = False


class UpdateGroupRequest(RequestModel):
    group_name: str | MISSING = MISSING
    display_name: str | MISSING = MISSING
    description: str | MISSING | None = MISSING
    root_password: str | MISSING | None = MISSING
    membership_type: MembershipType | MISSING = MISSING
    ldap: bool = False


class AddGroupMemberRequest(RequestModel):
    user_name: str
    is_owner: bool = False


class GroupUserRequest(RequestModel):
    user_name: str


class AddGroupPermissionRequest(RequestModel):
    permission_name: str


class GroupUserQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_name: str


class GroupPermissionQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_name: str


class GroupTypeaheadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | MISSING = MISSING


class GroupUserResponse(ResponseModel):
    user_name: str
    display_name: str | None
    email_address: str | None
    disabled: bool
    removed: str | None


class GroupSummaryResponse(ResponseModel):
    id: int
    group_name: str
    display_name: str | None
    description: str | None
    membership_type: MembershipType
    ldap: bool


class GroupResponse(GroupSummaryResponse):
    created: str | None
    owners: list[GroupUserResponse]
    members: list[GroupUserResponse]
    excluded_users: list[GroupUserResponse]
    permissions: list[str]
    root_password: str | MISSING | None = MISSING
    can_edit: bool
    can_edit_ldap: bool
    can_modify_membership: bool
    can_modify_ownership: bool
    can_add_permission: bool
    can_view_rootpassword: bool
    can_delete: bool


class GroupTypeaheadEntry(ResponseModel):
    group_name: str
    display_name: str | None
    tokens: list[str]


class GroupTypeaheadResponse(ResponseModel):
    data: list[GroupTypeaheadEntry]


class PermissionTypeaheadEntry(ResponseModel):
    permission_name: str
    tokens: list[str]


class PermissionTypeaheadResponse(ResponseModel):
    data: list[PermissionTypeaheadEntry]


GroupListQuery = ListQuery[Literal["id", "group_name", "display_name", "created"]]
GroupListResponse = ListResponse[GroupResponse]
