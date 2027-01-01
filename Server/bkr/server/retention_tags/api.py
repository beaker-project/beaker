# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import admin_auth_required
from bkr.server.retention_tags import queries, service
from bkr.server.retention_tags.queries import RetentionTagItem
from bkr.server.retention_tags.schemas import (
    CreateRetentionTagRequest,
    RetentionTagListQuery,
    RetentionTagListResponse,
    RetentionTagResponse,
    UpdateRetentionTagRequest,
)
from bkr.server.util import absolute_url


def _to_response(item: RetentionTagItem) -> RetentionTagResponse:
    return RetentionTagResponse(
        tag=item.tag,
        default=item.default,
        expire_in_days=item.expire_in_days,
        needs_product=item.needs_product,
    )


def to_list_response(
    page: Page[RetentionTagItem], query: RetentionTagListQuery
) -> RetentionTagListResponse:
    """Return the page as a response body."""
    entries = [_to_response(item) for item in page.entries]
    return RetentionTagListResponse.from_page(entries, page, query)


@app.route("/retention-tags", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=RetentionTagListResponse))
def get_retention_tags(query: RetentionTagListQuery) -> RetentionTagListResponse:
    return to_list_response(queries.list_retention_tags(session, query), query)


@app.route("/retention-tags/<tag>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=RetentionTagResponse, errors=(404,)))
def get_retention_tag(tag: str) -> RetentionTagResponse:
    return _to_response(queries.get_retention_tag(session, tag))


@app.route("/retention-tags", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_201=RetentionTagResponse, errors=(401, 403, 409, 415)))
def create_retention_tag(json: CreateRetentionTagRequest):
    service.create(session, json)
    location = absolute_url("/retention-tags/%s" % json.tag)
    item = queries.get_retention_tag(session, json.tag)
    return _to_response(item), 201, {"Location": location}


@app.route("/retention-tags/<tag>", methods=["PATCH"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_200=RetentionTagResponse, errors=(401, 403, 404, 409, 415)))
def update_retention_tag(tag: str, json: UpdateRetentionTagRequest) -> RetentionTagResponse:
    new_tag = service.update(session, tag, json)
    return _to_response(queries.get_retention_tag(session, new_tag))


@app.route("/retention-tags/<tag>", methods=["DELETE"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_retention_tag(tag: str):
    service.delete(session, tag)
    return "", 204
