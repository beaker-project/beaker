# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import AwareDatetime

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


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
