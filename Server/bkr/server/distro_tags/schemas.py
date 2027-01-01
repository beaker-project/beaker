# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


class DistroTagResponse(ResponseModel):
    id: int
    tag: str


DistroTagListQuery = ListQuery[Literal["id", "tag"]]
DistroTagListResponse = ListResponse[DistroTagResponse]
