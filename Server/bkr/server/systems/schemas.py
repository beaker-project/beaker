# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal, Self

from pydantic import (
    MISSING,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from bkr.server.core.schemas import (
    AccessPolicyResponse,
    DistroTreeNameResponse,
    FormModel,
    LabControllerResponse,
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


class SystemCommandRequest(RequestModel):
    action: Literal["on", "off", "interrupt", "clear_netboot"]
    only_if_current_user_matches: bool = False


class SystemCommandFormRequest(FormModel):
    action: Literal["on", "off", "interrupt", "clear_netboot"]
    only_if_current_user_matches: bool = False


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


PowerCommandListQuery = ListQuery[
    Literal[
        "id",
        "user",
        "user.user_name",
        "user.email_address",
        "user.display_name",
        "service",
        "submitted",
        "start_time",
        "finish_time",
        "action",
        "message",
        "status",
    ]
]
PowerCommandListResponse = ListResponse[PowerCommandResponse]


class ProvisionDistroTreeRequest(RequestModel):
    id: int


class ProvisionSystemRequest(RequestModel):
    distro_tree: ProvisionDistroTreeRequest
    ks_meta: str | None = None
    koptions: str | None = None
    koptions_post: str | None = None
    reboot: bool = False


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


_SystemSortField = Literal[
    "id",
    "fqdn",
    "status",
    "type",
    "vendor",
    "model",
    "serial",
    "location",
    "lender",
    "memory",
    "hypervisor",
    "numa_nodes",
    "owner",
    "user",
    "loaned_to",
    "loan_comment",
    "lab_controller",
    "power_type",
    "added_at",
    "inventoried_at",
    "reserved_at",
    "cpu.vendor",
    "cpu.model",
    "cpu.model_name",
    "cpu.family",
    "cpu.stepping",
    "cpu.speed",
    "cpu.processors",
    "cpu.cores",
    "cpu.sockets",
    "cpu.hyper",
]


class SystemListQuery(ListQuery[_SystemSortField]):
    scope: Literal["all", "available", "free", "mine", "removed"] = "all"
    distro_tree_id: int | MISSING = MISSING


class SystemsPageQuery(ListQuery[_SystemSortField]):
    """The query of the old pages, whose links can have other parameters too."""

    model_config = ConfigDict(extra="ignore")


class CpuSummaryResponse(ResponseModel):
    vendor: str | None
    model: int | None
    model_name: str | None
    family: int | None
    stepping: int | None
    speed: float | None
    processors: int | None
    cores: int | None
    sockets: int | None
    hyper: bool | None


class SystemSummaryResponse(ResponseModel):
    """A system in a list. The is_free is null without a login."""

    id: int
    fqdn: str
    status: Literal["Automated", "Broken", "Manual", "Removed"]
    type: str
    vendor: str | None
    model: str | None
    serial: str | None
    location: str | None
    lender: str | None
    memory: int | None
    hypervisor: str | None
    numa_nodes: int | None
    arches: list[str]
    pools: list[str]
    owner: str
    user: str | None
    loaned_to: str | None
    loan_comment: str | None
    lab_controller: str | None
    power_type: str | None
    notes: list[str]
    added_at: AwareDatetime
    inventoried_at: AwareDatetime | None
    reserved_at: AwareDatetime | None
    is_free: bool | None
    cpu: CpuSummaryResponse | None


SystemListResponse = ListResponse[SystemSummaryResponse]


_MAX_INT = 2**31 - 1

# bkr and the old pages send numbers as strings, and an empty one for no value
type _Number = Annotated[int, Field(strict=False, ge=-_MAX_INT, le=_MAX_INT)]
type _OptionalNumber = Annotated[
    _Number | None, BeforeValidator(lambda value: None if value == "" else value)
]
type _Status = Literal["Automated", "Broken", "Manual", "Removed"]
type _ReleaseAction = Literal["PowerOff", "LeaveOn", "ReProvision"]


class SystemOwnerRequest(RequestModel):
    user_name: str


class SystemLabControllerRequest(RequestModel):
    fqdn: str


class ReprovisionDistroTreeRequest(RequestModel):
    id: _Number


class ActiveAccessPolicyRequest(RequestModel):
    """Either the name of a pool, or custom for the own policy of the system."""

    pool_name: str | MISSING = MISSING
    custom: bool | MISSING = MISSING


class SystemFieldsRequest(RequestModel):
    owner: SystemOwnerRequest | MISSING = MISSING
    status: _Status | MISSING = MISSING
    status_reason: str | MISSING | None = MISSING
    type: Literal["Laptop", "Machine", "Prototype", "Resource"] | MISSING = MISSING
    arches: list[str] | MISSING | None = MISSING
    lab_controller_id: _OptionalNumber | MISSING = MISSING
    lab_controller: SystemLabControllerRequest | MISSING | None = MISSING
    power_type: str | MISSING = MISSING
    power_address: str | MISSING = MISSING
    power_user: str | MISSING | None = MISSING
    power_password: str | MISSING | None = MISSING
    power_id: str | MISSING | None = MISSING
    power_quiescent_period: _Number | MISSING = MISSING
    release_action: _ReleaseAction | MISSING = MISSING
    reprovision_distro_tree: ReprovisionDistroTreeRequest | MISSING | None = MISSING
    location: str | MISSING | None = MISSING
    lender: str | MISSING | None = MISSING
    kernel_type: str | MISSING = MISSING
    hypervisor: str | MISSING | None = MISSING
    vendor: str | MISSING | None = MISSING
    model: str | MISSING | None = MISSING
    serial_number: str | MISSING | None = MISSING
    mac_address: str | MISSING | None = MISSING
    memory: _OptionalNumber | MISSING = MISSING
    numa_nodes: _OptionalNumber | MISSING = MISSING
    active_access_policy: ActiveAccessPolicyRequest | MISSING = MISSING


class AddSystemRequest(SystemFieldsRequest):
    fqdn: str


class UpdateSystemRequest(SystemFieldsRequest):
    fqdn: str | MISSING = MISSING


class AddSystemFormRequest(FormModel):
    fqdn: str


class DiskResponse(ResponseModel):
    model: str | None
    size: int | None
    sector_size: int | None
    phys_sector_size: int | None


class HardwareScanResponse(ResponseModel):
    recipe_id: int
    job_id: str
    status: str


class ActiveAccessPolicyResponse(ResponseModel):
    """The pool_name is only there for the type pool."""

    type: Literal["custom", "pool"]
    pool_name: str | MISSING = MISSING


class SystemDetailsResponse(ResponseModel):
    """A system with everything the current user can see and do.

    The power settings are only there if the user can see them, and the details of
    the CPU only if they are known.
    """

    id: int
    fqdn: str
    owner: UserResponse
    notify_cc: list[str]
    status: _Status
    possible_statuses: list[_Status]
    status_reason: str | None
    status_since: AwareDatetime
    type: str
    possible_types: list[str]
    arches: list[str]
    possible_arches: list[str]
    lab_controller_id: int | None
    possible_lab_controllers: list[LabControllerResponse]
    possible_osmajors: list[str]
    kernel_type: str
    possible_kernel_types: list[str]
    location: str | None
    lender: str | None
    release_action: _ReleaseAction
    possible_release_actions: list[_ReleaseAction]
    reprovision_distro_tree: DistroTreeNameResponse | None
    has_power: bool
    has_console: bool
    power_type: str | MISSING | None = MISSING
    power_address: str | MISSING | None = MISSING
    power_user: str | MISSING | None = MISSING
    power_password: str | MISSING | None = MISSING
    power_id: str | MISSING | None = MISSING
    power_quiescent_period: int | MISSING = MISSING
    possible_power_types: list[str] | MISSING = MISSING
    created_date: AwareDatetime
    hardware_scan_date: AwareDatetime | None
    in_progress_scan: HardwareScanResponse | None
    hypervisor: str | None
    possible_hypervisors: list[str]
    vendor: str | None
    model: str | None
    serial_number: str | None
    mac_address: str | None
    memory: int | None
    numa_nodes: int | None
    cpu_model_name: str | None
    cpu_vendor: str | MISSING | None = MISSING
    cpu_model: int | MISSING | None = MISSING
    cpu_family: int | MISSING | None = MISSING
    cpu_flags: list[str] | MISSING = MISSING
    cpu_stepping: int | MISSING | None = MISSING
    cpu_speed: float | MISSING | None = MISSING
    cpu_processors: int | MISSING | None = MISSING
    cpu_cores: int | MISSING | None = MISSING
    cpu_sockets: int | MISSING | None = MISSING
    cpu_hyper: bool | MISSING | None = MISSING
    disks: list[DiskResponse]
    disk_space: int | None
    disk_count: int | None
    notes: list[SystemNoteResponse]
    pools: list[str]
    active_access_policy: ActiveAccessPolicyResponse
    access_policy: AccessPolicyResponse
    queue_size: int | None
    recipes_run_past_week: int
    recipes_aborted_past_week: int
    current_reservation: SystemReservationResponse | None
    previous_reservation: SystemReservationResponse | None
    current_loan: LoanResponse | None
    can_change_fqdn: bool
    can_add_to_pool: bool
    can_change_owner: bool
    can_edit_policy: bool
    can_change_notify_cc: bool
    can_change_status: bool
    can_change_type: bool
    can_change_hardware: bool
    can_change_power: bool
    can_change_notes: bool
    can_view_power: bool
    can_power: bool
    can_configure_netboot: bool
    can_take: bool
    can_return: bool
    can_borrow: bool
    can_lend: bool
    can_return_loan: bool
    can_reserve: bool
    can_remove_from_pool: dict[str, bool]
