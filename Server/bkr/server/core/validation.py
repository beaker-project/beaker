# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import re
from collections.abc import Callable, Collection
from types import FunctionType

import spectree
from flask import Request, Response
from pydantic import BaseModel, ValidationError
from spectree import SpecTree
from spectree.plugins.flask_plugin import FlaskPlugin

from bkr.common import __version__
from bkr.server.core.schemas import ProblemResponse
from bkr.server.flask_util import BadRequest400, UnsupportedMediaType415, read_json_request

_FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")


def _check_body(
    request: Request, json: type[BaseModel] | None, form: type[BaseModel] | None
) -> None:
    if form is not None and request.mimetype in _FORM_TYPES:
        return
    read_json_request(request)
    if json is None:
        raise UnsupportedMediaType415("The request body must be a form")


def _check_request(
    request: Request,
    response: Response | None,
    error: Exception | None,
    instance: object,
    model_adapter: object,
) -> None:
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


def _get_schema_name(model: type[BaseModel]) -> str:
    return re.sub(r"\W+", "_", model.__name__).strip("_")


class ApiResponse(spectree.Response):
    """The responses of an endpoint. Every endpoint can also return 400."""

    def __init__(
        self,
        *codes: str,
        errors: Collection[int] = (),
        media_type: str | None = None,
        **models: type[BaseModel],
    ) -> None:
        problems = {"HTTP_%s" % status: ProblemResponse for status in errors}
        super().__init__(*codes, **models, **problems)
        self.media_type = media_type

    def generate_spec(self, naming_strategy=_get_schema_name) -> dict[str, dict]:
        """Return the OpenAPI description, with errors as application/problem+json."""
        responses = super().generate_spec(naming_strategy)
        for status, response in responses.items():
            if int(status) >= 400:
                content = response["content"]
                content["application/problem+json"] = content.pop("application/json")
            elif self.media_type is not None and int(status) == 200:
                response["content"] = {self.media_type: {"schema": {"type": "string"}}}
        return responses


class ApiPlugin(FlaskPlugin):
    def get_func_operation_id(self, func: Callable, path: str, method: str) -> str:
        """Return the name of the function, clients are generated from it."""
        assert isinstance(func, FunctionType)
        return func.__name__

    def request_validation(self, request, query, json, form, headers, cookies) -> None:
        if json is not None or form is not None:
            _check_body(request, json, form)
        super().request_validation(request, query, json, form, headers, cookies)


api = SpecTree(
    "flask",
    backend=ApiPlugin,
    before=_check_request,
    after=_check_response,
    validation_error_status=400,
    validation_error_model=ProblemResponse,
    naming_strategy=_get_schema_name,
    nested_naming_strategy=lambda parent, child: child,
    mode="strict",
    title="Beaker",
    version=__version__,
)
pages = SpecTree(
    "flask",
    backend=ApiPlugin,
    before=_check_request,
    after=_check_response,
    validation_error_status=400,
)
