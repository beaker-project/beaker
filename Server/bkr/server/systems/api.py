# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.systems import queries
from bkr.server.systems.queries import ReservationItem
from bkr.server.systems.schemas import (
    ReservationListQuery,
    ReservationListResponse,
    ReservationResponse,
)


def _to_reservation_response(item: ReservationItem) -> ReservationResponse:
    return ReservationResponse(
        id=item.id,
        fqdn=item.fqdn,
        loaned_to=item.loaned_to,
        pools=item.pools,
        started_at=item.started.replace(tzinfo=UTC),
        user=item.user,
        type=item.type,
        recipe_id=item.recipe_id,
    )


def to_reservation_list_response(
    page: Page[ReservationItem], query: ReservationListQuery
) -> ReservationListResponse:
    """Return the page as a response body."""
    return ReservationListResponse.from_page(
        [_to_reservation_response(item) for item in page.entries], page, query
    )


@app.route("/reservations", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ReservationListResponse))
def get_reservations(query: ReservationListQuery) -> ReservationListResponse:
    page = queries.list_open_reservations(session, query, identity.current.user)
    return to_reservation_list_response(page, query)
