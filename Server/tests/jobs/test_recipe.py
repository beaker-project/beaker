# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import (
    LabController,
    MachineRecipe,
    RecipeReservationCondition,
    RecipeReservationRequest,
    RecipeTask,
    RecipeTaskParam,
    ReservationDuration,
    System,
    Task,
)


def test_add_task_counts_the_tasks():
    recipe = MachineRecipe()

    recipe.add_task(RecipeTask(name="/distribution/check-install"))
    recipe.add_task(RecipeTask(name="/distribution/reservesys"))

    assert len(recipe.tasks) == recipe.ttasks == 2


@pytest.mark.parametrize("seconds", [1, 99 * 60 * 60])
def test_reservation_duration(seconds):
    assert ReservationDuration.from_seconds(seconds).seconds == seconds


def test_reservation_duration_is_a_day_by_default():
    assert ReservationDuration.from_seconds(None).seconds == 86400


@pytest.mark.parametrize(
    ("seconds", "message"),
    [
        (-1, "at least 1 second"),
        (0, "at least 1 second"),
        (99 * 60 * 60 + 1, "exceeds maximum time of 99 hours"),
    ],
)
def test_reservation_duration_rejects_an_invalid_time(seconds, message):
    with pytest.raises(InvalidError, match=message):
        ReservationDuration(seconds)


def test_reservation_request_set_duration():
    reservation_request = RecipeReservationRequest(ReservationDuration(300))

    reservation_request.set_duration(ReservationDuration(600))

    assert reservation_request.duration == 600


def test_reservation_request_set_when():
    reservation_request = RecipeReservationRequest(ReservationDuration(300))

    reservation_request.set_when(RecipeReservationCondition.onfail)

    assert reservation_request.when == RecipeReservationCondition.onfail


def test_force_system():
    recipe = MachineRecipe()
    system = System(fqdn="test.example.com")

    recipe.force_system(system)

    assert recipe.host_requires == '<hostRequires force="test.example.com"/>'
    assert recipe.systems == [system]


def test_require_lab_controller():
    recipe = MachineRecipe()

    recipe.require_lab_controller(LabController(fqdn="lab.example.com"))

    assert '<labcontroller op="=" value="lab.example.com"/>' in recipe.host_requires


def test_recipe_task_from_task_sets_params_and_role():
    task = Task(name="/distribution/reservesys")

    recipe_task = RecipeTask.from_task(
        task, [RecipeTaskParam("RESERVETIME", "3600")], role="SERVERS"
    )

    assert recipe_task.name == "/distribution/reservesys"
    assert [(param.name, param.value) for param in recipe_task.params] == [("RESERVETIME", "3600")]
    assert recipe_task.role == "SERVERS"


def test_recipe_task_from_fetch_url_sets_params_and_role():
    params = [RecipeTaskParam("ARGS", "a"), RecipeTaskParam("ARGS", "b")]

    recipe_task = RecipeTask.from_fetch_url(
        "http://example.com/task.tar.gz", subdir="sub", params=params, role="CLIENTS"
    )

    assert recipe_task.name == "http://example.com/task.tar.gz sub"
    assert recipe_task.params == params
    assert recipe_task.role == "CLIENTS"
