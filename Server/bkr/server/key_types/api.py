# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from spectree import Response

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.key_types import queries, service
from bkr.server.key_types.queries import KeyTypeItem
from bkr.server.key_types.schemas import (
    CreateKeyTypeRequest,
    KeyTypeListQuery,
    KeyTypeListResponse,
    KeyTypeResponse,
    UpdateKeyTypeRequest,
)
from bkr.server.util import absolute_url


def _to_response(item: KeyTypeItem) -> KeyTypeResponse:
    return KeyTypeResponse(key_name=item.key_name, numeric=item.numeric)


def to_list_response(page: Page[KeyTypeItem], query: KeyTypeListQuery) -> KeyTypeListResponse:
    """Return the page as a response body."""
    entries = [_to_response(item) for item in page.entries]
    return KeyTypeListResponse.from_page(entries, page, query)


@app.route("/key-types", methods=["GET"])
@api.validate(resp=Response(HTTP_200=KeyTypeListResponse))
def get_key_types(query: KeyTypeListQuery) -> KeyTypeListResponse:
    return to_list_response(queries.list_key_types(session, query), query)


@app.route("/key-types/<key_name>", methods=["GET"])
@api.validate(resp=Response(HTTP_200=KeyTypeResponse))
def get_key_type(key_name: str) -> KeyTypeResponse:
    return _to_response(queries.get_key_type(session, key_name))


@app.route("/key-types", methods=["POST"])
@admin_auth_required
@api.validate(resp=Response(HTTP_201=KeyTypeResponse))
def create_key_type(json: CreateKeyTypeRequest):
    service.create(session, json)
    location = absolute_url("/key-types/%s" % json.key_name)
    item = queries.get_key_type(session, json.key_name)
    return _to_response(item), 201, {"Location": location}


@app.route("/key-types/<key_name>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=Response(HTTP_200=KeyTypeResponse))
def update_key_type(key_name: str, json: UpdateKeyTypeRequest) -> KeyTypeResponse:
    new_name = service.update(session, key_name, json)
    return _to_response(queries.get_key_type(session, new_name))


@app.route("/key-types/<key_name>", methods=["DELETE"])
@admin_auth_required
@api.validate(resp=Response("HTTP_204"))
def delete_key_type(key_name: str):
    service.delete(session, key_name)
    return "", 204
