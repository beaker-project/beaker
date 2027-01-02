# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import (
    MISSING,
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    StringConstraints,
)

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


def _check_location(url: str) -> str:
    url = url.rstrip("/") + "/"
    if len(url) > 255:
        raise ValueError("URL is longer than 255 characters")
    return url


LocationURL = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
    AfterValidator(_check_location),
]


class UpdateDistroTreeRequest(RequestModel):
    ks_meta: str | MISSING | None = MISSING
    kernel_options: str | MISSING | None = MISSING
    kernel_options_post: str | MISSING | None = MISSING


class AddLocationRequest(RequestModel):
    lab_controller: str
    url: LocationURL


class YumConfigQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lab: str = ""


class DistroTreeResponse(ResponseModel):
    id: int
    distro_id: int
    distro: str
    variant: str | None
    arch: str
    osmajor: str
    osminor: str | None
    created_at: AwareDatetime
    tags: list[str]


class LocationResponse(ResponseModel):
    """The URL of a distro tree in one lab."""

    id: int
    lab_controller: str
    url: str


class DistroTreeRepoResponse(ResponseModel):
    repo_id: str
    type: str | None
    path: str


class DistroTreeImageResponse(ResponseModel):
    type: Literal["kernel", "initrd", "live", "uimage", "uinitrd"]
    kernel_type: str
    path: str


class DistroTreeDetailsResponse(DistroTreeResponse):
    ks_meta: str | None
    kernel_options: str | None
    kernel_options_post: str | None
    can_edit: bool
    lab_controllers: list[LocationResponse]
    repos: list[DistroTreeRepoResponse]
    images: list[DistroTreeImageResponse]


DistroTreeListQuery = ListQuery[
    Literal["id", "distro", "variant", "arch", "osmajor", "osminor", "created_at"]
]
DistroTreeListResponse = ListResponse[DistroTreeResponse]
