# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest
from flask import Flask, Response

from bkr.server.core.schemas import FormModel, RequestModel
from bkr.server.core.validation import ApiResponse, api


class ExampleJsonRequest(RequestModel):
    name: str


class ExampleFormRequest(FormModel):
    name: str


@pytest.fixture
def client():
    app = Flask(__name__)

    @app.post("/no-body")
    @api.validate(resp=ApiResponse("HTTP_204"))
    def no_body():
        return "", 204

    @app.post("/json")
    @api.validate(resp=ApiResponse("HTTP_204"))
    def json_body(json: ExampleJsonRequest):
        return "", 204

    @app.post("/form")
    @api.validate(resp=ApiResponse("HTTP_204"))
    def form_body(form: ExampleFormRequest):
        return "", 204

    @app.get("/xml")
    @api.validate(resp=ApiResponse("HTTP_200", media_type="application/xml"))
    def xml():
        return Response("<job/>", mimetype="application/xml")

    return app.test_client()


def test_endpoint_without_a_body_accepts_an_empty_request(client):
    assert client.post("/no-body").status_code == 204


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [
        ("/json", {"json": {"name": "x"}}, 204),
        ("/json", {"json": {"name": 1}}, 400),
        ("/json", {"data": {"name": "x"}}, 415),
        ("/json", {}, 415),
        ("/form", {"data": {"name": "x"}}, 204),
        ("/form", {"data": {"other": "x"}}, 400),
        ("/form", {"json": {"name": "x"}}, 415),
        ("/form", {}, 415),
    ],
)
def test_body_must_have_the_declared_type(client, path, body, status):
    assert client.post(path, **body).status_code == status


def test_response_which_is_not_json_is_returned_unchanged(client):
    response = client.get("/xml")

    assert (response.mimetype, response.data) == ("application/xml", b"<job/>")


def test_openapi_has_the_media_type_of_the_response():
    response = ApiResponse("HTTP_200", errors=(404,), media_type="application/xml")
    response.bind_model_adapter(api.model_adapter)

    responses = response.generate_spec()

    assert responses["200"]["content"] == {"application/xml": {"schema": {"type": "string"}}}
    assert list(responses["404"]["content"]) == ["application/problem+json"]
