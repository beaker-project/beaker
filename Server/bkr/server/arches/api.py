# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from spectree import Response

from bkr.server.app import app
from bkr.server.arches.repository import ArchRepository
from bkr.server.arches.schemas import ArchListQuery, ArchListResponse, ArchResponse
from bkr.server.core.validation import api
from bkr.server.database import session


@app.route("/cpu-architectures", methods=["GET"])
@api.validate(resp=Response(HTTP_200=ArchListResponse))
def get_cpu_architectures(query: ArchListQuery) -> ArchListResponse:
    page = ArchRepository(session).list(query)
    entries = [ArchResponse(id=arch.id, arch=arch.arch or "") for arch in page.entries]
    return ArchListResponse.from_page(entries, page, query)
