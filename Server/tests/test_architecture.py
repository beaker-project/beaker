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
from bkr.server.model.base import AggregateRoot, DeclarativeMappedObject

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


FILE_NAMES = {
    "__init__.py",
    "api.py",
    "pages.py",
    "queries.py",
    "repository.py",
    "rpc.py",
    "schemas.py",
    "service.py",
}
CONVERTERS = {"jobs/xml.py"}
DOMAIN_SERVICES = {"jobs/submission.py"}
SERVICES = sorted(
    [*SERVER.glob("*/service.py"), *(SERVER / name for name in DOMAIN_SERVICES | CONVERTERS)]
)

ENDPOINTS_WITHOUT_RESPONSES = {
    "jobs/api.py": [
        "submit_job",
        "recipe_xml",
        "recipe_junit_xml",
        "get_recipe_log",
        "extend_watchdog",
        "extend_watchdog_by_taskspec",
        "extend_watchdog_by_fqdn",
        "get_recipe_task_log",
        "get_recipe_task_comments",
        "post_recipe_task_comment",
        "get_recipe_task_results",
        "get_recipe_task_result_log",
        "get_recipe_task_result_comments",
        "post_recipe_task_result_comment",
    ],
    "pools/api.py": ["update_system_pool_post", "save_access_policy_post"],
    "systems/api.py": [
        "save_system_access_policy_post",
        "update_reservation_put",
        "update_loan_put",
        "update_system_post",
    ],
}

CURRENT_USER_IN_MODELS = {
    "activity.py": 2,
    "distrolibrary.py": 1,
    "inventory.py": 43,
    "scheduler.py": 11,
    "tasklibrary.py": 1,
}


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


def field_changes(source: str) -> list[int]:
    """Return the lines which set a field of an object."""
    return [
        node.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
    ]


def undeclared_endpoints(source: str) -> list[str]:
    """Return the functions with a route but without api.validate."""
    endpoints = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef):
            decorators = {ast.unparse(item).partition("(")[0] for item in node.decorator_list}
            if "app.route" in decorators and "api.validate" not in decorators:
                endpoints.append(node.name)
    return endpoints


def models_in(annotation: object) -> Iterator[type]:
    """Yield the models used in a type annotation."""
    if isinstance(annotation, type) and issubclass(annotation, DeclarativeMappedObject):
        yield annotation
    for argument in get_args(annotation):
        yield from models_in(argument)


@pytest.mark.parametrize("path", OTHER_MODULES, ids=module_name)
def test_only_repositories_add_and_delete(path):
    assert session_writes(path.read_text()) == []


@pytest.mark.parametrize("path", SERVICES, ids=module_name)
def test_services_change_models_with_methods(path):
    assert field_changes(path.read_text()) == []


def test_feature_packages_have_the_same_file_names():
    paths = {path for package in FEATURE_PACKAGES for path in package.rglob("*.py")}
    unknown = {str(path.relative_to(SERVER)) for path in paths if path.name not in FILE_NAMES}
    assert unknown == DOMAIN_SERVICES | CONVERTERS


@pytest.mark.parametrize("path", REPOSITORIES, ids=module_name)
def test_repositories_do_not_write_sql(path):
    names = {
        node.attr
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Attribute)
    }
    assert names.isdisjoint({"connection", "values"})


def test_endpoints_declare_their_responses():
    undeclared = {
        str(path.relative_to(SERVER)): undeclared_endpoints(path.read_text())
        for path in SERVER.glob("*/api.py")
    }
    assert {path: names for path, names in undeclared.items() if names} == (
        ENDPOINTS_WITHOUT_RESPONSES
    )


def test_models_do_not_use_the_current_user_more_often():
    counts = {
        path.name: path.read_text().count("identity.current")
        for path in (SERVER / "model").glob("*.py")
    }
    assert {name: count for name, count in counts.items() if count} == CURRENT_USER_IN_MODELS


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
    assert AggregateRoot in repository.model.__bases__

    models = {
        model
        for method in vars(repository).values()
        if isfunction(method)
        for model in models_in(get_type_hints(method)["return"])
    }
    assert all(issubclass(model, repository.model) for model in models)
