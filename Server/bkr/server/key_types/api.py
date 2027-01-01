# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.key_types import service
from bkr.server.key_types.repository import KeyRepository
from bkr.server.key_types.schemas import (
    CreateKeyTypeRequest,
    KeyTypeListQuery,
    KeyTypeListResponse,
    KeyTypeResponse,
    UpdateKeyTypeRequest,
)
from bkr.server.model import Key
from bkr.server.util import absolute_url


def _to_response(key: Key) -> KeyTypeResponse:
    return KeyTypeResponse(key_name=key.key_name, numeric=bool(key.numeric))


def to_list_response(page: Page[Key], query: KeyTypeListQuery) -> KeyTypeListResponse:
    """Return the page as a response body."""
    entries = [_to_response(key) for key in page.entries]
    return KeyTypeListResponse.from_page(entries, page, query)


@app.route("/key-types", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=KeyTypeListResponse))
def get_key_types(query: KeyTypeListQuery) -> KeyTypeListResponse:
    return to_list_response(KeyRepository(session).list(query), query)


@app.route("/key-types/<key_name>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=KeyTypeResponse, errors=(404,)))
def get_key_type(key_name: str) -> KeyTypeResponse:
    return _to_response(service.get(session, key_name))


@app.route("/key-types", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_201=KeyTypeResponse, errors=(401, 403, 409, 415)))
def create_key_type(json: CreateKeyTypeRequest):
    key = service.create(session, json)
    location = absolute_url("/key-types/%s" % key.key_name)
    return _to_response(key), 201, {"Location": location}


@app.route("/key-types/<key_name>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=KeyTypeResponse, errors=(401, 403, 404, 409, 415)))
def update_key_type(key_name: str, json: UpdateKeyTypeRequest) -> KeyTypeResponse:
    return _to_response(service.update(session, key_name, json))


@app.route("/key-types/<key_name>", methods=["DELETE"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_key_type(key_name: str):
    service.delete(session, key_name)
    return "", 204
