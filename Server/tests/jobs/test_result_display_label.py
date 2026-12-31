# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.model import RecipeTask, RecipeTaskResult, Task


@pytest.fixture
def recipetask():
    return RecipeTask.from_task(Task(name="/distribution/check-install"))


def test_display_label_is_relative_to_the_task_name(recipetask):
    result = RecipeTaskResult(recipetask=recipetask, path="/distribution/check-install/Sysinfo")

    assert result.display_label == "Sysinfo"


def test_display_label_is_the_path_when_it_is_outside_the_task_name(recipetask):
    result = RecipeTaskResult(recipetask=recipetask, path="/start")

    assert result.display_label == "/start"


@pytest.mark.parametrize("path", ["/distribution/check-install", "/distribution/check-install/"])
def test_display_label_is_a_dot_for_the_task_name(recipetask, path):
    result = RecipeTaskResult(recipetask=recipetask, path=path)

    assert result.display_label == "./"


@pytest.mark.parametrize("path", [None, "", "/"])
def test_display_label_is_a_dot_without_a_path_and_a_log(recipetask, path):
    result = RecipeTaskResult(recipetask=recipetask, path=path)

    assert result.display_label == "./"


@pytest.mark.parametrize("path", [None, "", "/"])
def test_display_label_is_the_log_without_a_path(recipetask, path):
    result = RecipeTaskResult(recipetask=recipetask, path=path, log="Cancelled it")

    assert result.display_label == "Cancelled it"
