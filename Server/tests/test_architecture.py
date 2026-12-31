# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import ast
from collections.abc import Iterator
from importlib import import_module
from inspect import getmembers, isclass, isfunction
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

import bkr.server
from bkr.server.core.repository import Repository
from bkr.server.model.base import DeclarativeMappedObject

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
def test_repository_module_has_one_repository_for_its_root(path):
    module = import_module(module_name(path))
    defined = [
        member
        for _, member in getmembers(module, lambda member: isfunction(member) or isclass(member))
        if member.__module__ == module.__name__
    ]
    assert len(defined) == 1
    [repository] = defined
    assert issubclass(repository, Repository)

    models = {
        model
        for method in vars(repository).values()
        if isfunction(method)
        for model in models_in(get_type_hints(method)["return"])
    }
    assert models <= {repository.model}
