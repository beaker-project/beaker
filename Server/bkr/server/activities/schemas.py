# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from bkr.server.core.schemas import (
    DistroNameResponse,
    DistroTreeNameResponse,
    GroupSummaryResponse,
    ListQuery,
    ListResponse,
    ResponseModel,
    UserResponse,
)


class ActivityLabControllerResponse(ResponseModel):
    fqdn: str


class ActivitySystemResponse(ResponseModel):
    fqdn: str


class ActivityPoolResponse(ResponseModel):
    id: int
    name: str


class ActivityJobResponse(ResponseModel):
    id: int
    t_id: str


class ActivityRecipeSetResponse(ResponseModel):
    id: int
    t_id: str


class ActivityRecipeSetWithJobResponse(ActivityRecipeSetResponse):
    job: ActivityJobResponse


class ActivityRecipeResponse(ResponseModel):
    id: int
    t_id: str
    whiteboard: str | None
    recipeset: ActivityRecipeSetResponse


class BaseActivityResponse(ResponseModel):
    id: int
    created: AwareDatetime
    user: UserResponse | None
    service: str
    action: str
    field_name: str
    old_value: str | None
    new_value: str | None


class OtherActivityResponse(BaseActivityResponse):
    """A change of something which has no activity log of its own."""

    type: Literal["activity"]


class DistroActivityResponse(BaseActivityResponse):
    type: Literal["distro_activity"]
    distro: DistroNameResponse


class DistroTreeActivityResponse(BaseActivityResponse):
    type: Literal["distro_tree_activity"]
    distro_tree: DistroTreeNameResponse


class GroupActivityResponse(BaseActivityResponse):
    type: Literal["group_activity"]
    group: GroupSummaryResponse


class LabControllerActivityResponse(BaseActivityResponse):
    type: Literal["lab_controller_activity"]
    lab_controller: ActivityLabControllerResponse


class SystemActivityResponse(BaseActivityResponse):
    type: Literal["system_activity"]
    system: ActivitySystemResponse


class PoolActivityResponse(BaseActivityResponse):
    type: Literal["system_pool_activity"]
    pool: ActivityPoolResponse


class UserActivityResponse(BaseActivityResponse):
    type: Literal["user_activity"]
    object: UserResponse


class JobActivityResponse(BaseActivityResponse):
    type: Literal["job_activity"]
    job: ActivityJobResponse


class RecipeSetActivityResponse(BaseActivityResponse):
    type: Literal["recipeset_activity"]
    recipeset: ActivityRecipeSetWithJobResponse


class RecipeActivityResponse(BaseActivityResponse):
    type: Literal["recipe_activity"]
    recipe: ActivityRecipeResponse


type ActivityResponse = Annotated[
    OtherActivityResponse
    | DistroActivityResponse
    | DistroTreeActivityResponse
    | GroupActivityResponse
    | LabControllerActivityResponse
    | SystemActivityResponse
    | PoolActivityResponse
    | UserActivityResponse
    | JobActivityResponse
    | RecipeSetActivityResponse
    | RecipeActivityResponse,
    Field(discriminator="type"),
]

ActivitySortField = Literal[
    "id",
    "type",
    "service",
    "created",
    "field_name",
    "action",
    "old_value",
    "new_value",
]

ActivityListQuery = ListQuery[ActivitySortField]
DistroActivityListQuery = ListQuery[Literal[ActivitySortField, "distro", "distro.name"]]
DistroTreeActivityListQuery = ListQuery[
    Literal[
        ActivitySortField,
        "distro_tree.distro",
        "distro_tree.distro.name",
        "distro_tree.variant",
        "distro_tree.arch",
    ]
]
GroupActivityListQuery = ListQuery[Literal[ActivitySortField, "group", "group.group_name"]]
LabControllerActivityListQuery = ListQuery[
    Literal[ActivitySortField, "lab_controller", "lab_controller.fqdn"]
]
SystemActivityListQuery = ListQuery[Literal[ActivitySortField, "system", "system.fqdn"]]
OneSystemActivityListQuery = ListQuery[
    Literal[
        ActivitySortField,
        "user",
        "user.user_name",
        "user.email_address",
        "user.display_name",
    ]
]
PoolActivityListQuery = ListQuery[
    Literal[
        ActivitySortField,
        "pool",
        "pool.name",
        "pool.owner.user_name",
        "pool.owner.group_name",
    ]
]


class ActivityListResponse(ListResponse[ActivityResponse]):
    pass


DistroActivityListResponse = ListResponse[DistroActivityResponse]
DistroTreeActivityListResponse = ListResponse[DistroTreeActivityResponse]
GroupActivityListResponse = ListResponse[GroupActivityResponse]
LabControllerActivityListResponse = ListResponse[LabControllerActivityResponse]
SystemActivityListResponse = ListResponse[SystemActivityResponse]
PoolActivityListResponse = ListResponse[PoolActivityResponse]
