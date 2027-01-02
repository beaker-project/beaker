# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal, Self

from pydantic import MISSING, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from bkr.server.core.schemas import (
    ListQuery,
    ListResponse,
    RequestModel,
    ResponseModel,
    UserResponse,
)

InstallOption = Annotated[str, Field(max_length=1024)]
Cost = Annotated[float, Field(gt=-(10**14), lt=10**14, allow_inf_nan=False)]
Measure = Annotated[int, Field(gt=-(10**10), lt=10**10)]


class ReservationResponse(ResponseModel):
    id: int
    fqdn: str
    loaned_to: str | None
    pools: list[str]
    started_at: AwareDatetime
    user: str
    type: str
    recipe_id: int | None


ReservationListQuery = ListQuery[Literal["id", "fqdn", "loaned_to", "started_at", "user", "type"]]
ReservationListResponse = ListResponse[ReservationResponse]


class ExcludedFamilyRequest(RequestModel):
    """An OS version, or the whole family if the osminor is null."""

    arch: str
    osmajor: str
    osminor: str | None = None


class ReplaceExcludedFamiliesRequest(RequestModel):
    entries: list[ExcludedFamilyRequest]


class ExcludedFamilyResponse(ResponseModel):
    arch: str
    osmajor: str
    osminor: str | None


class ExcludedFamiliesResponse(ResponseModel):
    entries: list[ExcludedFamilyResponse]


class SaveSystemInstallOptionsRequest(RequestModel):
    ks_meta: InstallOption | None = None
    kernel_options: InstallOption | None = None
    kernel_options_post: InstallOption | None = None


class SystemInstallOptionsEntryResponse(ResponseModel):
    """The options of an arch, of a family if it has an osmajor, or of one OS version."""

    arch: str
    osmajor: str | None
    osminor: str | None
    ks_meta: str
    kernel_options: str
    kernel_options_post: str


class SystemInstallOptionsResponse(ResponseModel):
    entries: list[SystemInstallOptionsEntryResponse]


class AddKeyValueRequest(RequestModel):
    key_name: str
    key_value: str | int


class KeyValueResponse(ResponseModel):
    id: str
    key_name: str
    key_value: str | int


class KeyValuesResponse(ResponseModel):
    entries: list[KeyValueResponse]


class UpdateLabInfoRequest(RequestModel):
    orig_cost: Cost | MISSING | None = MISSING
    curr_cost: Cost | MISSING | None = MISSING
    dimensions: Annotated[str, Field(max_length=255)] | MISSING | None = MISSING
    weight: Measure | MISSING | None = MISSING
    wattage: Measure | MISSING | None = MISSING
    cooling: Measure | MISSING | None = MISSING


class LabInfoResponse(ResponseModel):
    orig_cost: float | None
    curr_cost: float | None
    dimensions: str | None
    weight: int | None
    wattage: int | None
    cooling: int | None


class NotifyCcResponse(ResponseModel):
    notify_cc: list[str]


class AddSystemNoteRequest(RequestModel):
    text: str


class UpdateSystemNoteRequest(RequestModel):
    """A note can only be marked as deleted."""

    deleted: Literal["now"]


class SystemNoteResponse(ResponseModel):
    id: int
    user: UserResponse | None
    created: AwareDatetime
    deleted: AwareDatetime | None
    text: str


class AccessPolicyFilterQuery(BaseModel):
    """Selects the rules of the current user, of the given users or of the given groups."""

    model_config = ConfigDict(extra="forbid")

    mine: str = ""
    user: list[str] = []
    group: list[str] = []

    @model_validator(mode="after")
    def _check_filters(self) -> Self:
        if len(self.model_fields_set) > 1:
            raise ValueError("Set only one of mine, user and group")
        return self


class LoanRequest(RequestModel):
    message: str | None = None


class ProblemReportRequest(RequestModel):
    message: str | None = None
    recipe_id: int | None = None


class LoanRecipientRequest(RequestModel):
    user_name: str


class GrantLoanRequest(RequestModel):
    """Without a recipient the system is lent to the current user."""

    recipient: LoanRecipientRequest | str | None = None
    comment: str | None = None


class UpdateLoanRequest(RequestModel):
    """A loan can only be returned."""

    finish: Literal["now"]


class EndReservationRequest(RequestModel):
    """A reservation can only be ended."""

    finish_time: Literal["now"]


class LoanResponse(ResponseModel):
    recipient: str
    recipient_user: UserResponse
    comment: str | None


class ReturnedLoanResponse(ResponseModel):
    """Empty, because the system is not on loan any more."""


class SystemReservationResponse(ResponseModel):
    type: str
    user: UserResponse
    start_time: AwareDatetime
    finish_time: AwareDatetime | None
    recipe_id: int | None


class CurrentReservationResponse(ResponseModel):
    """The recipe_id and start_time are only there if a recipe uses the system."""

    user: UserResponse
    user_name: str
    recipe_id: str | MISSING = MISSING
    start_time: str | MISSING = MISSING


class SystemStatusResponse(ResponseModel):
    condition: Literal["Automated", "Broken", "Manual", "Removed"]
    current_loan: LoanResponse | None
    current_reservation: CurrentReservationResponse | None
