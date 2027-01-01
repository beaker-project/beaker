# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server import identity
from bkr.server.app import app
from bkr.server.configuration import queries, service
from bkr.server.configuration.queries import Setting, SettingValue
from bkr.server.configuration.schemas import (
    CreateSettingValueRequest,
    SettingListQuery,
    SettingListResponse,
    SettingResponse,
    SettingValueListQuery,
    SettingValueListResponse,
    SettingValueResponse,
)
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.util import absolute_url


def _to_value_response(value: SettingValue) -> SettingValueResponse:
    return SettingValueResponse(
        id=value.id,
        value=value.value,
        valid_from_at=value.valid_from.replace(tzinfo=UTC),
        modified_at=value.modified.replace(tzinfo=UTC),
        user=value.user,
    )


def _to_response(setting: Setting) -> SettingResponse:
    return SettingResponse(
        name=setting.name,
        description=setting.description,
        numeric=setting.numeric,
        readonly=setting.readonly,
        current_value=setting.current_value,
        next_value=_to_value_response(setting.next_value) if setting.next_value else None,
    )


def to_list_response(page: Page[Setting], query: SettingListQuery) -> SettingListResponse:
    """Return the page as a response body."""
    entries = [_to_response(setting) for setting in page.entries]
    return SettingListResponse.from_page(entries, page, query)


@app.route("/settings", methods=["GET"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=SettingListResponse, errors=(401, 403)))
def get_settings(query: SettingListQuery) -> SettingListResponse:
    return to_list_response(queries.list_settings(session, query), query)


@app.route("/settings/<name>", methods=["GET"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=SettingResponse, errors=(401, 403, 404)))
def get_setting(name: str) -> SettingResponse:
    return _to_response(queries.get_setting(session, name))


@app.route("/settings/<name>/values", methods=["GET"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=SettingValueListResponse, errors=(401, 403, 404)))
def get_setting_values(name: str, query: SettingValueListQuery) -> SettingValueListResponse:
    page = queries.list_values(session, name, query)
    entries = [_to_value_response(value) for value in page.entries]
    return SettingValueListResponse.from_page(entries, page, query)


@app.route("/settings/<name>/values/<int:id>", methods=["GET"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=SettingValueResponse, errors=(401, 403, 404)))
def get_setting_value(name: str, id: int) -> SettingValueResponse:
    return _to_value_response(queries.get_value(session, name, id))


@app.route("/settings/<name>/values", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_201=SettingValueResponse, errors=(401, 403, 404, 415)))
def create_setting_value(name: str, json: CreateSettingValueRequest):
    id = service.set_value(
        session, name, json.value, user=identity.current.user, valid_from=json.valid_from_at
    )
    value = queries.get_value(session, name, id)
    location = absolute_url("/settings/%s/values/%s" % (name, id))
    return _to_value_response(value), 201, {"Location": location}


@app.route("/settings/<name>/values/<int:id>", methods=["DELETE"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_setting_value(name: str, id: int):
    service.delete_value(session, name, id)
    return "", 204
