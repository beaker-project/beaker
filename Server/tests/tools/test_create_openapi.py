# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import json
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path

import pytest
from openapi_spec_validator import validate
from pydantic import BaseModel

import bkr.server
from bkr.server.core.schemas import FormModel, RequestModel, ResponseModel


@pytest.fixture(scope="module")
def openapi() -> dict:
    command = Path(sys.executable).with_name("beaker-create-openapi")
    return json.loads(subprocess.run([command], check=True, stdout=subprocess.PIPE).stdout)


def subclasses(model: type[BaseModel]) -> Iterator[type[BaseModel]]:
    for subclass in model.__subclasses__():
        yield subclass
        yield from subclasses(subclass)


def test_openapi_is_valid(openapi):
    validate(openapi)


def test_openapi_has_no_html_pages(openapi):
    assert "/key-types" in openapi["paths"]
    assert "/keytypes/" not in openapi["paths"]


def test_operations_are_named_after_their_functions(openapi):
    assert openapi["paths"]["/power-types/{id}"]["delete"]["operationId"] == "delete_power_type"


def test_errors_are_problem_json(openapi):
    responses = openapi["paths"]["/power-types"]["post"]["responses"]

    assert set(responses) == {"201", "400", "401", "403", "409", "415"}
    assert responses["409"]["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/ProblemResponse"}}
    }


def test_schemas_have_different_names():
    for path in Path(bkr.server.__file__).parent.glob("*/schemas.py"):
        import_module("bkr.server.%s.schemas" % path.parent.name)
    models = {
        model for base in (FormModel, RequestModel, ResponseModel) for model in subclasses(base)
    }
    counts = Counter(model.__name__ for model in models)
    assert [name for name, count in counts.items() if count > 1] == []
