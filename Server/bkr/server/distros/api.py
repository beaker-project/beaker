# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import functools
from collections.abc import Callable
from datetime import UTC

from flask.typing import ResponseReturnValue

from bkr.server import identity
from bkr.server.api.executed_tasks import list_executed_tasks
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.distros import queries, service
from bkr.server.distros.queries import DistroItem, TreeOfDistro
from bkr.server.distros.schemas import (
    AddDistroTagRequest,
    DistroDetailsResponse,
    DistroListQuery,
    DistroListResponse,
    DistroResponse,
    TreeOfDistroResponse,
)
from bkr.server.flask_util import Forbidden403, auth_required
from bkr.server.model import DistroTree


def _to_response(item: DistroItem) -> DistroResponse:
    return DistroResponse(
        id=item.id,
        name=item.name,
        osmajor=item.osmajor,
        osminor=item.osminor,
        created_at=item.created.replace(tzinfo=UTC),
        tags=item.tags,
    )


def to_list_response(page: Page[DistroItem], query: DistroListQuery) -> DistroListResponse:
    """Return the page as a response body."""
    return DistroListResponse.from_page([_to_response(item) for item in page.entries], page, query)


def to_details_response(
    item: DistroItem, trees: list[TreeOfDistro], can_edit: bool
) -> DistroDetailsResponse:
    """Return the distro and its trees as a response body."""
    return DistroDetailsResponse(
        id=item.id,
        name=item.name,
        osmajor=item.osmajor,
        osminor=item.osminor,
        created_at=item.created.replace(tzinfo=UTC),
        tags=item.tags,
        can_edit=can_edit,
        trees=[
            TreeOfDistroResponse(
                id=tree.id,
                variant=tree.variant,
                arch=tree.arch,
                lab_controllers=tree.lab_controllers,
            )
            for tree in trees
        ],
    )


def _tag_permission_required(
    view: Callable[..., ResponseReturnValue],
) -> Callable[..., ResponseReturnValue]:
    @auth_required
    @functools.wraps(view)
    def wrapper(*args, **kwargs) -> ResponseReturnValue:
        if not service.can_tag(identity.current.user):
            raise Forbidden403("You do not have permission to tag distros")
        return view(*args, **kwargs)

    return wrapper


@app.route("/distros/", methods=["GET"], strict_slashes=False)
@api.validate(resp=ApiResponse(HTTP_200=DistroListResponse))
def get_distros(query: DistroListQuery) -> DistroListResponse:
    return to_list_response(queries.list_distros(session, query), query)


@app.route("/distros/<int:distro_id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=DistroDetailsResponse, errors=(404,)))
def get_distro(distro_id: int) -> DistroDetailsResponse:
    return to_details_response(
        queries.get_distro(session, distro_id),
        queries.list_trees(session, distro_id),
        can_edit=service.can_tag(identity.current.user),
    )


@app.route("/distros/<int:distro_id>/tags/", methods=["POST"])
@_tag_permission_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_distro_tag(distro_id: int, json: AddDistroTagRequest):
    service.add_tag(session, distro_id, json, user=identity.current.user)
    return "", 204


@app.route("/distros/<int:distro_id>/tags/<tag>", methods=["DELETE"])
@_tag_permission_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def remove_distro_tag(distro_id: int, tag: str):
    service.remove_tag(session, distro_id, tag, user=identity.current.user)
    return "", 204


@app.route("/distros/<int:distro_id>/executed-tasks/", methods=["GET"])
def get_distro_executed_tasks(distro_id: int):
    queries.get_distro(session, distro_id)
    return list_executed_tasks(DistroTree.distro_id == distro_id)
