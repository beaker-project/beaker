# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


class ArchResponse(ResponseModel):
    id: int
    arch: str


ArchListQuery = ListQuery[Literal["id", "arch"]]
ArchListResponse = ListResponse[ArchResponse]
