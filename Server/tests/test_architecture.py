# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import ast
from collections.abc import Iterator
from importlib import import_module
from inspect import getmembers, isfunction
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

import bkr.server
from bkr.server.model import Arch, ConfigItem, Job, Key, OSMajor, OSVersion, RetentionTag
from bkr.server.model.base import DeclarativeMappedObject

AGGREGATE_ROOTS = {Arch, ConfigItem, Job, Key, OSMajor, OSVersion, RetentionTag}
WRITE_METHODS = {"add", "add_all", "delete", "merge"}

SERVER = Path(bkr.server.__file__).parent
REPOSITORIES = sorted(set(SERVER.glob("*/repository.py")) - {SERVER / "core/repository.py"})
FEATURE_PACKAGES = {path.parent for path in [*REPOSITORIES, *SERVER.glob("*/service.py")]}
OTHER_MODULES = sorted(
    path
    for package in FEATURE_PACKAGES
    for path in package.rglob("*.py")
    if path.name != "repository.py"
)


def module_name(path: Path) -> str:
    return ".".join(("bkr.server", *path.relative_to(SERVER).with_suffix("").parts))


def session_writes(source: str) -> list[int]:
    """Return the lines which call a write method of the session."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in WRITE_METHODS
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "session"
    ]


def models_in(annotation: object) -> Iterator[type]:
    """Yield the models used in a type annotation."""
    if isinstance(annotation, type) and issubclass(annotation, DeclarativeMappedObject):
        yield annotation
    for argument in get_args(annotation):
        yield from models_in(argument)


@pytest.mark.parametrize("path", OTHER_MODULES, ids=module_name)
def test_only_repositories_add_and_delete(path):
    assert session_writes(path.read_text()) == []


@pytest.mark.parametrize("path", REPOSITORIES, ids=module_name)
def test_repositories_use_only_aggregate_roots(path):
    module = import_module(module_name(path))
    functions = [
        function
        for _, function in getmembers(module, isfunction)
        if function.__module__ == module.__name__
    ]
    models = {
        model
        for function in functions
        for annotation in get_type_hints(function).values()
        for model in models_in(annotation)
    }

    assert models
    assert models <= AGGREGATE_ROOTS
