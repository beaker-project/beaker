# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import MISSING, AwareDatetime, BaseModel, ConfigDict

from bkr.server.core.schemas import (
    ListQuery,
    ListResponse,
    RequestModel,
    ResponseModel,
    UserResponse,
)


class CreateUserRequest(RequestModel):
    user_name: str
    display_name: str
    email_address: str


class UpdateUserRequest(RequestModel):
    user_name: str | MISSING = MISSING
    display_name: str | MISSING = MISSING
    email_address: str | MISSING = MISSING
    password: str | MISSING | None = MISSING
    root_password: str | MISSING | None = MISSING
    notify_job_completion: bool | MISSING = MISSING
    notify_broken_system: bool | MISSING = MISSING
    notify_system_loan: bool | MISSING = MISSING
    notify_group_membership: bool | MISSING = MISSING
    notify_reservesys: bool | MISSING = MISSING
    disabled: bool | MISSING = MISSING
    removed: Literal["now"] | MISSING | None = MISSING


class AddSubmissionDelegateRequest(RequestModel):
    user_name: str


class CreateKeystoneTrustRequest(RequestModel):
    openstack_username: str
    openstack_password: str
    openstack_project_name: str
    openstack_user_domain_name: str | None = None
    openstack_project_domain_name: str | None = None


class SubmissionDelegateQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_name: str


class UserTypeaheadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | MISSING = MISSING


class SSHPublicKeyResponse(ResponseModel):
    id: int
    keytype: str
    pubkey: str
    ident: str


class UserDetailsResponse(UserResponse):
    id: int
    can_edit: bool
    can_change_password: bool
    can_edit_keystone_trust: bool
    root_password: str | MISSING | None = MISSING
    root_password_changed: AwareDatetime | MISSING | None = MISSING
    root_password_expiry: AwareDatetime | MISSING | None = MISSING
    ssh_public_keys: list[SSHPublicKeyResponse] | MISSING = MISSING
    submission_delegates: list[UserResponse] | MISSING = MISSING
    notify_job_completion: bool | MISSING = MISSING
    notify_broken_system: bool | MISSING = MISSING
    notify_system_loan: bool | MISSING = MISSING
    notify_group_membership: bool | MISSING = MISSING
    notify_reservesys: bool | MISSING = MISSING
    openstack_trust_id: str | MISSING | None = MISSING
    job_count: int
    reservation_count: int
    loan_count: int
    owned_system_count: int
    owned_pool_count: int
    group_membership_count: int


class CurrentUserResponse(UserDetailsResponse):
    is_admin: bool | MISSING = MISSING
    proxied_by_user: UserDetailsResponse | MISSING = MISSING


class KeystoneTrustResponse(ResponseModel):
    openstack_trust_id: str


class UserTypeaheadEntry(ResponseModel):
    user_name: str
    display_name: str | None
    tokens: list[str]


class UserTypeaheadResponse(ResponseModel):
    data: list[UserTypeaheadEntry]


UserListQuery = ListQuery[
    Literal["id", "user_name", "display_name", "email_address", "disabled", "removed"]
]
UserListResponse = ListResponse[UserResponse]
