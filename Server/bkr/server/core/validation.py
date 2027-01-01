# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import Request, Response
from pydantic import ValidationError
from spectree import SpecTree

from bkr.server.flask_util import BadRequest400, UnsupportedMediaType415, read_json_request

_FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")


def _check_body(request: Request, error: Exception | None) -> None:
    context = getattr(request, "context", None)
    form, json = getattr(context, "form", None), getattr(context, "json", None)
    if request.mimetype in _FORM_TYPES and (error is not None or form is not None):
        return
    read_json_request(request)
    if error is None and json is None:
        raise UnsupportedMediaType415("The request body must be a form")


def _check_request(
    request: Request,
    response: Response | None,
    error: Exception | None,
    instance: object,
    model_adapter: object,
) -> None:
    if request.method in ("PATCH", "POST", "PUT"):
        _check_body(request, error)
    if isinstance(error, ValidationError):
        raise BadRequest400(
            "Invalid request",
            errors=[
                {"field": ".".join(str(part) for part in detail["loc"]), "message": detail["msg"]}
                for detail in error.errors()
            ],
        )


def _check_response(
    request: Request,
    response: Response,
    error: Exception | None,
    instance: object,
    model_adapter: object,
) -> None:
    if error is not None:
        raise error


api = SpecTree("flask", before=_check_request, after=_check_response, validation_error_status=400)
pages = SpecTree("flask", before=_check_request, after=_check_response, validation_error_status=400)
