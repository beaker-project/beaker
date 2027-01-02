# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Self

import isodate
from pydantic import (
    MISSING,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)


def _parse_time(value: object) -> datetime:
    try:
        parsed = isodate.parse_datetime(value)
        if parsed.tzinfo is None:
            raise ValueError("missing timezone")
        return parsed.astimezone(isodate.UTC).replace(tzinfo=None, microsecond=0)
    except AttributeError, TypeError, ValueError, OverflowError, isodate.ISO8601Error:
        raise ValueError(
            "must be an RFC 3339 time with a timezone, for example 2026-01-31T12:00:00Z"
        )


RequestTime = Annotated[datetime, BeforeValidator(_parse_time)]
MembershipType = Literal["normal", "ldap", "inverted"]
AccessPermission = Literal[
    "view",
    "view_power",
    "edit_policy",
    "edit_system",
    "loan_any",
    "loan_self",
    "control_system",
    "reserve",
]


class RequestModel(BaseModel):
    """Base class for request bodies."""

    model_config = ConfigDict(strict=True, extra="forbid")


class FormModel(BaseModel):
    """Base class for form bodies, where a value is a string and an empty one is not set."""

    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _remove_empty_values(cls, values: dict[str, object]) -> dict[str, object]:
        return {name: value for name, value in values.items() if value != ""}


class ResponseModel(BaseModel):
    """Base class for response bodies."""

    model_config = ConfigDict(strict=True, extra="forbid")


class FieldErrorResponse(ResponseModel):
    field: str
    message: str


class ProblemResponse(ResponseModel):
    """An error as application/problem+json (RFC 9457)."""

    title: str
    status: int
    detail: str | MISSING = MISSING
    errors: list[FieldErrorResponse] | MISSING = MISSING


class UserResponse(ResponseModel):
    """A user inside another object, or in a list."""

    user_name: str
    display_name: str | None
    email_address: str | None
    disabled: bool
    removed: AwareDatetime | None


class GroupSummaryResponse(ResponseModel):
    """A group inside another object."""

    id: int
    group_name: str
    display_name: str | None
    description: str | None
    membership_type: MembershipType
    ldap: bool


class DistroNameResponse(ResponseModel):
    id: int
    name: str


class DistroTreeNameResponse(ResponseModel):
    id: int
    distro: DistroNameResponse
    variant: str | None
    arch: str


class LabControllerResponse(ResponseModel):
    id: int
    fqdn: str | None
    disabled: bool
    is_removed: bool
    removed: AwareDatetime | None
    user_name: str
    email_address: str | None
    display_name: str | None


class PowerCommandResponse(ResponseModel):
    id: int
    user: UserResponse | None
    service: str
    submitted: AwareDatetime
    start_time: AwareDatetime | None
    finish_time: AwareDatetime | None
    action: str
    message: str | None
    status: Literal["Queued", "Running", "Completed", "Failed", "Aborted"]


class KickstartLinkResponse(ResponseModel):
    id: int
    href: str


class InstallationResponse(ResponseModel):
    id: int
    created: AwareDatetime
    distro_tree: DistroTreeNameResponse | None
    arch: str | None
    distro_name: str | None
    osmajor: str | None
    osminor: str | None
    variant: str | None
    tree_url: str | None
    kernel_path: str | None
    initrd_path: str | None
    image_path: str | None
    kernel_options: str | None
    kickstart: KickstartLinkResponse | None
    commands: list[PowerCommandResponse]
    rebooted: AwareDatetime | None
    install_started: AwareDatetime | None
    install_finished: AwareDatetime | None
    postinstall_finished: AwareDatetime | None


class LogResponse(ResponseModel):
    id: int
    path: str
    href: str


class OpenStackInstanceResponse(ResponseModel):
    id: str
    floating_ip: str


class AddAccessPolicyRuleRequest(RequestModel):
    """A new rule for one user, one group or everybody."""

    permission: AccessPermission
    user: str | None = None
    group: str | None = None
    everybody: bool = False

    @model_validator(mode="after")
    def _check_subject(self) -> Self:
        if [bool(self.user), bool(self.group), self.everybody].count(True) != 1:
            raise ValueError("Set exactly one of user, group and everybody")
        return self


class AccessPolicyRuleRequest(AddAccessPolicyRuleRequest):
    """A rule of a whole policy. A rule with an id is kept, one without is new."""

    id: int | MISSING = MISSING


class SaveAccessPolicyRequest(RequestModel):
    rules: list[AccessPolicyRuleRequest]


class AccessPolicyRuleQuery(BaseModel):
    """Selects the rules with one of the permissions for the users, groups or everybody."""

    model_config = ConfigDict(extra="forbid")

    permission: list[AccessPermission]
    user: list[str] | MISSING = MISSING
    group: list[str] | MISSING = MISSING
    everybody: str | MISSING = MISSING

    @model_validator(mode="after")
    def _check_subject(self) -> Self:
        if self.user is MISSING and self.group is MISSING and self.everybody is MISSING:
            raise ValueError("Set user, group or everybody")
        return self


class AccessPolicyRuleResponse(ResponseModel):
    id: int
    user: str | None
    group: str | None
    everybody: bool
    permission: AccessPermission


class AccessPermissionResponse(ResponseModel):
    value: AccessPermission
    label: str


class AccessPolicyResponse(ResponseModel):
    """An access policy. The id is null if the system has no policy."""

    id: int | None
    rules: list[AccessPolicyRuleResponse]
    possible_permissions: list[AccessPermissionResponse]


class ListQuery[SortField: str](BaseModel):
    """The query parameters of a list which can be sorted by SortField."""

    model_config = ConfigDict(extra="forbid")

    q: str = ""
    page: int = Field(default=1, ge=1)
    page_size: int | MISSING = Field(default=MISSING, ge=1)
    sort_by: SortField | MISSING = MISSING
    order: Literal["asc", "desc"] = "asc"

    def with_default_page_size(self, page_size: int) -> Self:
        """Return the query with this page size if the request has none."""
        if self.page_size is not MISSING:
            return self
        return self.model_copy(update={"page_size": page_size})


@dataclass(frozen=True)
class Page[Entry]:
    entries: list[Entry]
    count: int
    page: int
    page_size: int


class ListResponse[Entry: ResponseModel](ResponseModel):
    """One page of a list."""

    entries: list[Entry]
    count: int
    page: int
    page_size: int
    q: str | MISSING = MISSING
    sort_by: str | MISSING = MISSING
    order: Literal["asc", "desc"] | MISSING = MISSING

    @classmethod
    def from_page(cls, entries: Sequence[Entry], page: Page, query: ListQuery) -> Self:
        """Return the response for a page whose entries are already converted."""
        is_sorted = query.sort_by is not MISSING
        return cls(
            entries=list(entries),
            count=page.count,
            page=page.page,
            page_size=page.page_size,
            q=query.q or MISSING,
            sort_by=query.sort_by,
            order=query.order if is_sorted else MISSING,
        )
