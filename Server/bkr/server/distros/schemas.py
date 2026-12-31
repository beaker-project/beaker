# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import AwareDatetime, StringConstraints

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel


class AddDistroTagRequest(RequestModel):
    tag: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class DistroResponse(ResponseModel):
    id: int
    name: str
    osmajor: str
    osminor: str | None
    created_at: AwareDatetime
    tags: list[str]


class TreeOfDistroResponse(ResponseModel):
    id: int
    variant: str | None
    arch: str
    lab_controllers: list[str]


class DistroDetailsResponse(DistroResponse):
    can_edit: bool
    trees: list[TreeOfDistroResponse]


DistroListQuery = ListQuery[Literal["id", "name", "osmajor", "osminor", "created_at"]]
DistroListResponse = ListResponse[DistroResponse]
