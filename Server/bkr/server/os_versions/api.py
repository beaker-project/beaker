# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.os_versions import queries, service
from bkr.server.os_versions.queries import OSMajorItem, OSVersionItem
from bkr.server.os_versions.schemas import (
    InstallOptionsEntryResponse,
    InstallOptionsResponse,
    OSMajorResponse,
    OSVersionListQuery,
    OSVersionListResponse,
    OSVersionResponse,
    ReplaceInstallOptionsRequest,
    UpdateOSMajorRequest,
    UpdateOSVersionRequest,
)


def _to_version_response(item: OSVersionItem) -> OSVersionResponse:
    return OSVersionResponse(
        id=item.id,
        osmajor=item.osmajor,
        alias=item.alias,
        osminor=item.osminor,
        arches=item.arches,
    )


def _to_major_response(item: OSMajorItem) -> OSMajorResponse:
    return OSMajorResponse(osmajor=item.osmajor, alias=item.alias, arches=item.arches)


def _get_install_options_response(name: str) -> InstallOptionsResponse:
    return InstallOptionsResponse(
        entries=[
            InstallOptionsEntryResponse(
                arch=item.arch,
                ks_meta=item.ks_meta,
                kernel_options=item.kernel_options,
                kernel_options_post=item.kernel_options_post,
            )
            for item in queries.list_install_options(session, name)
        ]
    )


def to_list_response(page: Page[OSVersionItem], query: OSVersionListQuery) -> OSVersionListResponse:
    """Return the page as a response body."""
    entries = [_to_version_response(item) for item in page.entries]
    return OSVersionListResponse.from_page(entries, page, query)


@app.route("/os-versions", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=OSVersionListResponse))
def get_os_versions(query: OSVersionListQuery) -> OSVersionListResponse:
    return to_list_response(queries.list_os_versions(session, query), query)


@app.route("/os-versions/<int:id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=OSVersionResponse, errors=(404,)))
def get_os_version(id: int) -> OSVersionResponse:
    return _to_version_response(queries.get_os_version(session, id))


@app.route("/os-versions/<int:id>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=OSVersionResponse, errors=(401, 403, 404, 415)))
def update_os_version(id: int, json: UpdateOSVersionRequest) -> OSVersionResponse:
    service.update_version(session, id, json)
    return _to_version_response(queries.get_os_version(session, id))


@app.route("/os-majors/<name>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=OSMajorResponse, errors=(404,)))
def get_os_major(name: str) -> OSMajorResponse:
    return _to_major_response(queries.get_os_major(session, name))


@app.route("/os-majors/<name>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=OSMajorResponse, errors=(401, 403, 404, 415)))
def update_os_major(name: str, json: UpdateOSMajorRequest) -> OSMajorResponse:
    service.update_major(session, name, json)
    return _to_major_response(queries.get_os_major(session, name))


@app.route("/os-majors/<name>/install-options", methods=["GET"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=InstallOptionsResponse, errors=(401, 403, 404)))
def get_os_major_install_options(name: str) -> InstallOptionsResponse:
    return _get_install_options_response(name)


@app.route("/os-majors/<name>/install-options", methods=["PUT"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=InstallOptionsResponse, errors=(401, 403, 404, 415)))
def replace_os_major_install_options(
    name: str, json: ReplaceInstallOptionsRequest
) -> InstallOptionsResponse:
    service.replace_install_options(session, name, json)
    return _get_install_options_response(name)
