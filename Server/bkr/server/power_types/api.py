# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server import identity
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.model import PowerType
from bkr.server.power_types import service
from bkr.server.power_types.repository import PowerTypeRepository
from bkr.server.power_types.schemas import (
    CreatePowerTypeRequest,
    PowerTypeListQuery,
    PowerTypeListResponse,
    PowerTypeResponse,
)
from bkr.server.util import absolute_url


def _to_response(power_type: PowerType) -> PowerTypeResponse:
    return PowerTypeResponse(id=power_type.id, name=power_type.name)


def to_list_response(page: Page[PowerType], query: PowerTypeListQuery) -> PowerTypeListResponse:
    """Return the page as a response body."""
    entries = [_to_response(power_type) for power_type in page.entries]
    return PowerTypeListResponse.from_page(entries, page, query)


@app.route("/power-types", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PowerTypeListResponse))
def get_power_types(query: PowerTypeListQuery) -> PowerTypeListResponse:
    return to_list_response(PowerTypeRepository(session).list(query), query)


@app.route("/power-types/<int:id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PowerTypeResponse, errors=(404,)))
def get_power_type(id: int) -> PowerTypeResponse:
    return _to_response(service.get(session, id))


@app.route("/power-types", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_201=PowerTypeResponse, errors=(401, 403, 409, 415)))
def create_power_type(json: CreatePowerTypeRequest):
    power_type = service.create(session, json, identity.current.user)
    location = absolute_url("/power-types/%s" % power_type.id)
    return _to_response(power_type), 201, {"Location": location}


@app.route("/power-types/<int:id>", methods=["DELETE"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_power_type(id: int):
    service.delete(session, id, identity.current.user)
    return "", 204
