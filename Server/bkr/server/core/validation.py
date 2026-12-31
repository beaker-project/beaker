# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import Request, Response
from pydantic import ValidationError
from spectree import SpecTree

from bkr.server.flask_util import BadRequest400, read_json_request


def _check_request(
    request: Request,
    response: Response | None,
    error: Exception | None,
    instance: object,
    model_adapter: object,
) -> None:
    if request.method in ("PATCH", "POST", "PUT"):
        read_json_request(request)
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
