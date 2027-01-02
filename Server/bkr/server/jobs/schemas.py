# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import (
    MISSING,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
)

from bkr.server.core.schemas import (
    DistroTreeNameResponse,
    FormModel,
    InstallationResponse,
    LogResponse,
    RequestModel,
    ResponseModel,
    UserResponse,
)
from bkr.server.model import (
    GroupMembershipType,
    RecipeReservationCondition,
    TaskPriority,
    TaskResult,
    TaskStatus,
)


class UpdateJobRequest(RequestModel):
    whiteboard: str | MISSING | None = Field(default=MISSING, max_length=4096)
    retention_tag: str | MISSING = MISSING
    product: str | MISSING | None = MISSING
    cc: list[str] | str | MISSING = MISSING


class UpdateJobResponse(ResponseModel):
    id: int
    whiteboard: str | None
    retention_tag: str
    product: str | None
    cc: list[str]


class TaskParamRequest(RequestModel):
    name: str
    value: str


class TaskRequest(RequestModel):
    """A task from the task library, or from fetch_url if it is given."""

    name: str | None = None
    role: str | None = None
    params: list[TaskParamRequest] = []
    fetch_url: str | None = None
    fetch_subdir: str | None = None


class RepoRequest(RequestModel):
    name: str
    url: str


class ReservationRequest(RequestModel):
    duration: int | None = None
    when: Annotated[RecipeReservationCondition, Field(strict=False)] = (
        RecipeReservationCondition.always
    )


class UpdateReservationRequest(RequestModel):
    """The reservation of an existing recipe, a field which is not sent is not changed."""

    reserve: bool
    duration: int | MISSING | None = MISSING
    when: Annotated[RecipeReservationCondition, Field(strict=False)] | MISSING = MISSING


class UpdateReservationResponse(ResponseModel):
    """The reservation of a recipe, with the default values if nothing is reserved."""

    id: int | None
    recipe_id: int | None
    reserve: bool
    duration: int
    when: RecipeReservationCondition


class DistroRequest(RequestModel):
    """A distro which is not in Beaker."""

    tree_url: str | None
    initrd_path: str | None
    kernel_path: str | None
    arch: str
    osmajor: str | None
    osminor: str = "0"
    name: str | None = None
    variant: str | None = None
    image_path: str | None = None


class RecipeRequest(RequestModel):
    """A recipe, whose distro is a distroRequires filter or a distro which is not in Beaker."""

    distro: str | DistroRequest
    host_requires: str
    tasks: list[TaskRequest]
    partitions: str | None = None
    whiteboard: str | None = None
    role: str | None = None
    kickstart: str | None = None
    ks_appends: list[str | None] = []
    ks_meta: str | None = None
    kernel_options: str | None = None
    kernel_options_post: str | None = None
    autopick_random: bool = False
    panic: str | None = None
    reservation: ReservationRequest | None = None
    packages: list[str] = []
    repos: list[RepoRequest] = []


class GuestRecipeRequest(RecipeRequest):
    guestname: str | None = None
    guestargs: str | None = None


class MachineRecipeRequest(RecipeRequest):
    guests: list[GuestRecipeRequest] = []


class RecipeSetRequest(RequestModel):
    recipes: list[MachineRecipeRequest]
    priority: Annotated[TaskPriority | None, Field(strict=False)] = None


class SubmitJobRequest(RequestModel):
    recipesets: list[RecipeSetRequest]
    owner: str | None = None
    group: str | None = None
    retention_tag: str | None = None
    product: str | None = None
    whiteboard: str | None = None
    cc: list[str] = []
    extra_xml: str | None = None


def _as_list(value: object) -> object:
    return value if isinstance(value, list) else [value]


class ReserveWorkflowRequest(FormModel):
    """The form of the reserve workflow page."""

    distro_tree_id: Annotated[list[int], BeforeValidator(_as_list)] = []
    pick: Literal["auto", "fqdn", "lab"] = "auto"
    system: str | None = None
    lab: str | None = None
    reserve_duration: int | None = None
    whiteboard: str | None = None
    ks_meta: str | None = None
    koptions: str | None = None
    koptions_post: str | None = None


class SubmitInventoryJobRequest(RequestModel):
    fqdn: str
    dryrun: bool = False


class SubmitInventoryJobResponse(ResponseModel):
    job_id: str | None
    recipe_id: int | None
    status: str | None
    job_xml: str


class UpdateRecipeSetStatusRequest(RequestModel):
    status: Literal["Cancelled"]
    msg: str | None = None


class AddCommentRequest(RequestModel):
    comment: str = Field(max_length=4000)


class CommentResponse(ResponseModel):
    """A comment on a recipe set, a task or a result."""

    id: int
    user: UserResponse
    comment: str
    created: AwareDatetime


class CommentsResponse(ResponseModel):
    entries: list[CommentResponse]


class UpdateRecipeSetRequest(RequestModel):
    """The new values of a recipe set, a field which is not sent is not changed."""

    priority: Annotated[TaskPriority, Field(strict=False)] | MISSING = MISSING
    waived: bool | MISSING = MISSING


class RecipeLogResponse(LogResponse):
    """A log of a recipe, a task or a result."""

    start_time: AwareDatetime | None


class RecipeTaskParamResponse(ResponseModel):
    id: int
    name: str | None
    value: str | None


class RecipeTaskLibraryResponse(ResponseModel):
    """The task in the task library."""

    id: int
    name: str


class RecipeTaskResultResponse(ResponseModel):
    id: int
    path: str | None
    message: str | None
    result: TaskResult
    score: float | None
    start_time: AwareDatetime | None
    logs: list[RecipeLogResponse]
    comments: list[CommentResponse]
    can_comment: bool


class RecipeTaskResponse(ResponseModel):
    id: int
    t_id: str
    recipe_id: int
    name: str
    version: str | None
    role: str | None
    status: TaskStatus
    result: TaskResult
    is_finished: bool
    start_time: AwareDatetime | None
    finish_time: AwareDatetime | None
    fetch_url: str | None
    fetch_subdir: str
    params: list[RecipeTaskParamResponse]
    task: RecipeTaskLibraryResponse | None
    distro_tree: DistroTreeNameResponse | None
    logs: list[RecipeLogResponse]
    comments: list[CommentResponse]
    can_comment: bool


class RecipeTaskDetailsResponse(RecipeTaskResponse):
    """A task with its results."""

    results: list[RecipeTaskResultResponse]


class RecipeSystemResponse(ResponseModel):
    id: int
    fqdn: str


class SystemResourceResponse(ResponseModel):
    """The Beaker system which runs the recipe."""

    type: Literal["system"]
    fqdn: str | None
    system: RecipeSystemResponse


class GuestResourceResponse(ResponseModel):
    """The virtual machine which runs a guest recipe."""

    type: Literal["guest"]
    fqdn: str | None


class VirtResourceResponse(ResponseModel):
    """The OpenStack instance which ran the recipe in Beaker 29 or older."""

    type: Literal["virt"]
    fqdn: str | None
    instance_id: str
    floating_ip: str | None
    instance_created: AwareDatetime | None
    instance_deleted: AwareDatetime | None


RecipeResourceResponse = Annotated[
    SystemResourceResponse | GuestResourceResponse | VirtResourceResponse,
    Field(discriminator="type"),
]


class RecipeRepoResponse(ResponseModel):
    name: str | None
    url: str | None


class RecipePartitionResponse(ResponseModel):
    name: str
    type: str
    size: str
    fs: str | MISSING = MISSING


class PossibleSystemResponse(ResponseModel):
    fqdn: str


class RecipeNameResponse(ResponseModel):
    id: int
    t_id: str
    whiteboard: str | None


class RecipeFieldsResponse(ResponseModel):
    """The fields which machine recipes and guest recipes have."""

    id: int
    t_id: str
    recipe_id: int
    job_id: str
    position_in_job: int
    whiteboard: str | None
    role: str | None
    status: TaskStatus
    result: TaskResult
    is_finished: bool
    is_deleted: bool
    reviewed: bool | None
    start_time: AwareDatetime | None
    finish_time: AwareDatetime | None
    time_remaining_seconds: int | None
    distro_tree: DistroTreeNameResponse | None
    resource: RecipeResourceResponse | None
    installation: InstallationResponse | None
    logs: list[RecipeLogResponse]
    packages: list[str]
    repos: list[RecipeRepoResponse]
    partitions: list[RecipePartitionResponse]
    ks_appends: list[str | None]
    ks_meta: str | None
    kernel_options: str | None
    kernel_options_post: str | None
    possible_systems: list[PossibleSystemResponse]
    reservation_request: UpdateReservationResponse
    reservation_held_by_recipes: list[RecipeNameResponse]
    can_edit: bool
    can_comment: bool
    can_set_reviewed_state: bool
    can_update_reservation_request: bool
    clone_href: str
    ntasks: int | None
    ptasks: int | None
    wtasks: int | None
    ftasks: int | None
    ktasks: int | None
    ttasks: int | None


class RecipeSetGuestRecipeResponse(RecipeFieldsResponse):
    guestname: str | None
    guestargs: str | None
    tasks: list[RecipeTaskDetailsResponse]


class RecipeSetMachineRecipeResponse(RecipeFieldsResponse):
    guest_recipes: list[RecipeSetGuestRecipeResponse]
    tasks: list[RecipeTaskResponse]


class RecipeSetFieldsResponse(ResponseModel):
    """The fields of a recipe set without its recipes."""

    id: int
    t_id: str
    status: TaskStatus
    priority: TaskPriority
    waived: bool
    queue_time: AwareDatetime
    is_finished: bool
    can_cancel: bool
    can_change_priority: bool
    can_comment: bool
    can_waive: bool
    allowed_priorities: list[TaskPriority]
    possible_priorities: list[TaskPriority]
    comments: list[CommentResponse]
    clone_href: str
    ntasks: int | None
    ptasks: int | None
    wtasks: int | None
    ftasks: int | None
    ktasks: int | None
    ttasks: int | None


class RecipeSetResponse(RecipeSetFieldsResponse):
    machine_recipes: list[RecipeSetMachineRecipeResponse]


class JobGroupResponse(ResponseModel):
    id: int
    group_name: str
    display_name: str | None
    description: str | None
    membership_type: GroupMembershipType
    ldap: bool


class JobRetentionTagResponse(ResponseModel):
    tag: str
    needs_product: bool


class JobProductResponse(ResponseModel):
    name: str


class JobFieldsResponse(ResponseModel):
    """The fields of a job without its recipe sets.

    The possible retention tags and products are only sent if the user may change them.
    """

    id: int
    t_id: str
    submitter: UserResponse
    owner: UserResponse
    group: JobGroupResponse | None
    status: TaskStatus
    result: TaskResult
    is_finished: bool
    is_deleted: bool
    whiteboard: str | None
    cc: list[str]
    submitted_time: AwareDatetime
    retention_tag: str
    product: str | None
    recipe_count: int
    possible_retention_tags: list[JobRetentionTagResponse] | MISSING = MISSING
    possible_products: list[JobProductResponse] | MISSING = MISSING
    can_cancel: bool
    can_change_product: bool
    can_change_retention_tag: bool
    can_delete: bool
    can_edit: bool
    clone_href: str
    ntasks: int | None
    ptasks: int | None
    wtasks: int | None
    ftasks: int | None
    ktasks: int | None
    ttasks: int | None


class RecipeRecipeSetResponse(RecipeSetFieldsResponse):
    """The recipe set of a recipe, with its job."""

    job: JobFieldsResponse


class GuestRecipeResponse(RecipeSetGuestRecipeResponse):
    hostrecipe: RecipeFieldsResponse
    recipeset: RecipeRecipeSetResponse


class MachineRecipeResponse(RecipeFieldsResponse):
    guest_recipes: list[RecipeSetGuestRecipeResponse]
    tasks: list[RecipeTaskDetailsResponse]
    recipeset: RecipeRecipeSetResponse


class RecipeResponse(RootModel[MachineRecipeResponse | GuestRecipeResponse]):
    """A machine recipe, or a guest recipe with the recipe of its host."""


class UpdateRecipeRequest(RequestModel):
    """The new values of a recipe, a field which is not sent is not changed."""

    whiteboard: str | MISSING | None = Field(default=MISSING, max_length=4096)
    reviewed: bool | MISSING = MISSING


class ResultsXmlQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_logs: bool = True


class ExtendWatchdogRequest(RequestModel):
    """How many seconds the recipe may still run, 0 ends it now."""

    kill_time: int


class ExtendWatchdogResponse(ResponseModel):
    seconds: int


class TaskResultSummaryResponse(ResponseModel):
    id: int
    label: str
    result: TaskResult
    score: int | None
    started_at: AwareDatetime | None
    logs: list[LogResponse]


class TaskResultsResponse(ResponseModel):
    entries: list[TaskResultSummaryResponse]
