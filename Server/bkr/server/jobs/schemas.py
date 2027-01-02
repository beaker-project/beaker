# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import MISSING, AwareDatetime, BeforeValidator, Field

from bkr.server.core.schemas import FormModel, RequestModel, ResponseModel, UserResponse
from bkr.server.model import RecipeReservationCondition, TaskPriority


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
