# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated

from pydantic import MISSING, Field

from bkr.server.core.schemas import RequestModel, ResponseModel
from bkr.server.model import RecipeReservationCondition, TaskPriority


class UpdateJobRequest(RequestModel):
    whiteboard: str | None | MISSING = Field(default=MISSING, max_length=4096)
    retention_tag: str | MISSING = MISSING
    product: str | None | MISSING = MISSING
    cc: list[str] | str | MISSING = MISSING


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


class SubmitInventoryJobRequest(RequestModel):
    fqdn: str
    dryrun: bool = False


class SubmitInventoryJobResponse(ResponseModel):
    job_id: str | None
    recipe_id: int | None
    status: str | None
    job_xml: str
