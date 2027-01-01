# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from spectree import Response

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import api
from bkr.server.database import session
from bkr.server.distro_tags.repository import DistroTagRepository
from bkr.server.distro_tags.schemas import (
    DistroTagListQuery,
    DistroTagListResponse,
    DistroTagResponse,
)
from bkr.server.model import DistroTag


def to_list_response(page: Page[DistroTag], query: DistroTagListQuery) -> DistroTagListResponse:
    """Return the page as a response body."""
    entries = [
        DistroTagResponse(id=distro_tag.id, tag=distro_tag.tag or "") for distro_tag in page.entries
    ]
    return DistroTagListResponse.from_page(entries, page, query)


@app.route("/tags", methods=["GET"])
@api.validate(resp=Response(HTTP_200=DistroTagListResponse))
def get_distro_tags(query: DistroTagListQuery) -> DistroTagListResponse:
    return to_list_response(DistroTagRepository(session).list(query), query)
