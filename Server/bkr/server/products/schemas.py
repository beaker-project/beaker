# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


class ProductResponse(ResponseModel):
    id: int
    name: str


ProductListQuery = ListQuery[Literal["id", "name"]]
ProductListResponse = ListResponse[ProductResponse]
