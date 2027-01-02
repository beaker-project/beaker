# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import urllib.parse
from datetime import UTC

from flask import Response

from bkr.server import identity
from bkr.server.api.executed_tasks import list_executed_tasks
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.distro_trees.repository import DistroTreeRepository
from bkr.server.distro_trees.schemas import (
    AddLocationRequest,
    DistroTreeDetailsResponse,
    DistroTreeImageResponse,
    DistroTreeListQuery,
    DistroTreeListResponse,
    DistroTreeRepoResponse,
    DistroTreeResponse,
    LocationResponse,
    UpdateDistroTreeRequest,
    YumConfigQuery,
)
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    admin_auth_required,
    convert_internal_errors,
)
from bkr.server.model import DistroTree, LabController, Recipe, User
from bkr.server.rpc.distrotrees import DistroTrees as DistroTreesRPC


def _to_response(distro_tree: DistroTree) -> DistroTreeResponse:
    distro = distro_tree.distro
    return DistroTreeResponse(
        id=distro_tree.id,
        distro_id=distro.id,
        distro=distro.name,
        variant=distro_tree.variant,
        arch=distro_tree.arch.arch or "",
        osmajor=distro.osversion.osmajor.osmajor or "",
        osminor=distro.osversion.osminor,
        created_at=distro_tree.date_created.replace(tzinfo=UTC),
        tags=sorted(distro.tags),
    )


def to_list_response(page: Page[DistroTree], query: DistroTreeListQuery) -> DistroTreeListResponse:
    """Return the page as a response body."""
    return DistroTreeListResponse.from_page(
        [_to_response(distro_tree) for distro_tree in page.entries], page, query
    )


def to_details_response(distro_tree: DistroTree, user: User | None) -> DistroTreeDetailsResponse:
    """Return the distro tree with its locations, install options, repos and images."""
    locations = [
        LocationResponse(id=assoc.id, lab_controller=assoc.lab_controller.fqdn, url=assoc.url)
        for assoc in distro_tree.lab_controller_assocs
        if not assoc.lab_controller.removed
    ]
    return DistroTreeDetailsResponse(
        **dict(_to_response(distro_tree)),
        ks_meta=distro_tree.ks_meta,
        kernel_options=distro_tree.kernel_options,
        kernel_options_post=distro_tree.kernel_options_post,
        can_edit=user is not None and user.is_admin(),
        lab_controllers=sorted(
            locations, key=lambda location: (location.lab_controller, location.url)
        ),
        repos=[
            DistroTreeRepoResponse(repo_id=repo.repo_id, type=repo.repo_type, path=repo.path)
            for repo in distro_tree.repos
        ],
        images=[
            DistroTreeImageResponse(
                type=image.image_type.value,
                kernel_type=image.kernel_type.kernel_type,
                path=image.path,
            )
            for image in distro_tree.images
        ],
    )


@app.route("/distrotrees/", methods=["GET"], strict_slashes=False)
@api.validate(resp=ApiResponse(HTTP_200=DistroTreeListResponse))
def get_distro_trees(query: DistroTreeListQuery) -> DistroTreeListResponse:
    return to_list_response(DistroTreeRepository(session).list(query), query)


def load_distro_tree(distro_tree_id: int) -> DistroTree:
    """Return the distro tree with the given id, or answer 404."""
    distro_tree = DistroTreeRepository(session).get(distro_tree_id)
    if distro_tree is None:
        raise NotFound404("No such distro tree %s" % distro_tree_id)
    return distro_tree


def _get_lab_controller(fqdn: str) -> LabController:
    lab_controller = LabController.query.filter_by(fqdn=fqdn).one_or_none()
    if lab_controller is None:
        raise BadRequest400("No such lab controller %s" % fqdn)
    return lab_controller


@app.route("/distrotrees/<int:distro_tree_id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=DistroTreeDetailsResponse, errors=(404,)))
def get_distro_tree(distro_tree_id: int) -> DistroTreeDetailsResponse:
    return to_details_response(load_distro_tree(distro_tree_id), identity.current.user)


@app.route("/distrotrees/<int:distro_tree_id>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=DistroTreeDetailsResponse, errors=(401, 403, 404, 415)))
def update_distro_tree(
    distro_tree_id: int, json: UpdateDistroTreeRequest
) -> DistroTreeDetailsResponse:
    distro_tree = load_distro_tree(distro_tree_id)
    for name, new in json.model_dump().items():
        old = getattr(distro_tree, name)
        if (new or "") != (old or ""):
            setattr(distro_tree, name, new)
            distro_tree.record_activity(
                user=identity.current.user,
                service="HTTP",
                action="Changed",
                field="InstallOption:%s" % name,
                old=old,
                new=new,
            )
    return to_details_response(distro_tree, identity.current.user)


@app.route("/distrotrees/<int:distro_tree_id>/lab-controllers/", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_distro_tree_location(distro_tree_id: int, json: AddLocationRequest):
    """
    Add the URL of the distro tree in a lab.

    It replaces the URL with the same scheme in that lab, if there is one.
    """
    distro_tree = load_distro_tree(distro_tree_id)
    lab_controller = _get_lab_controller(json.lab_controller)
    with convert_internal_errors():
        DistroTreesRPC.add_distro_urls(distro_tree, lab_controller, [json.url], service="HTTP")
    return "", 204


@app.route(
    "/distrotrees/<int:distro_tree_id>/lab-controllers/<int:location_id>", methods=["DELETE"]
)
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def remove_distro_tree_location(distro_tree_id: int, location_id: int):
    distro_tree = load_distro_tree(distro_tree_id)
    for location in distro_tree.lab_controller_assocs:
        if location.id == location_id:
            break
    else:
        raise NotFound404("%s has no location %s" % (distro_tree, location_id))
    distro_tree.record_activity(
        user=identity.current.user,
        service="HTTP",
        action="Removed",
        field="lab_controller_assocs",
        old="%s %s" % (location.lab_controller, location.url),
    )
    distro_tree.lab_controller_assocs.remove(location)
    return "", 204


@app.route("/distrotrees/<int:distro_tree_id>/executed-tasks/", methods=["GET"])
def get_distro_tree_executed_tasks(distro_tree_id: int):
    distro_tree = load_distro_tree(distro_tree_id)
    return list_executed_tasks(Recipe.distro_tree == distro_tree)


def _create_yum_config(distro_tree_id: int, query: YumConfigQuery) -> Response:
    distro_tree = load_distro_tree(distro_tree_id)
    if query.lab:
        lab_controller = _get_lab_controller(query.lab)
    elif distro_tree.lab_controller_assocs:
        lab_controller = distro_tree.lab_controller_assocs[0].lab_controller
    else:
        raise NotFound404("%s is not present in any lab" % distro_tree)
    base = distro_tree.url_in_lab(lab_controller, scheme="http")
    if not base:
        raise NotFound404("%s is not present in lab %s" % (distro_tree, lab_controller))
    if not distro_tree.repos:
        return Response("# No repos for %s" % distro_tree, mimetype="text/plain")
    sections = [
        "[%s]\nname=%s\nbaseurl=%s\nenabled=1\ngpgcheck=0\n"
        % (repo.repo_id, repo.repo_id, urllib.parse.urljoin(base, repo.path))
        for repo in distro_tree.repos
    ]
    return Response("\n".join(sections), mimetype="text/plain")


@app.route("/distrotrees/yum_config/<int:distro_tree_id>", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="text/plain"))
def get_yum_config(distro_tree_id: int, query: YumConfigQuery) -> Response:
    """
    Returns a yum repo file with all the repos of the given distro tree.

    :param distro_tree_id: ID of the distro tree.
    :queryparam lab: FQDN of the lab controller to use in the repo URLs. If it
        is not given, any lab controller which has the distro tree is used.
    """
    return _create_yum_config(distro_tree_id, query)


@app.route("/distrotrees/yum_config/<int:distro_tree_id>/<path:filename>", methods=["GET"])
@api.validate(resp=ApiResponse("HTTP_200", errors=(404,), media_type="text/plain"))
def get_named_yum_config(distro_tree_id: int, filename: str, query: YumConfigQuery) -> Response:
    """Returns the same file. The name in the URL is only for the download."""
    return _create_yum_config(distro_tree_id, query)
