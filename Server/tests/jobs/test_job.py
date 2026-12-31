# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import (
    GuestRecipe,
    Job,
    MachineRecipe,
    Recipe,
    RecipeSet,
    RecipeTask,
    RetentionTag,
    User,
)


def add_tasks(recipe: Recipe, count: int) -> None:
    for number in range(count):
        recipe.add_task(RecipeTask(name=f"/distribution/task{number}"))


@pytest.fixture
def host() -> MachineRecipe:
    recipe = MachineRecipe()
    add_tasks(recipe, 2)
    return recipe


@pytest.fixture
def guest() -> GuestRecipe:
    recipe = GuestRecipe()
    add_tasks(recipe, 3)
    return recipe


def create_job(recipesets: list[RecipeSet]) -> Job:
    return Job(
        owner=User(user_name="owner"),
        retention_tag=RetentionTag(tag="scratch"),
        recipesets=recipesets,
    )


def test_job_counts_the_tasks_of_all_recipes(host, guest):
    first = RecipeSet([host])
    second = RecipeSet([guest])

    job = create_job([first, second])

    assert (first.ttasks, second.ttasks, job.ttasks) == (2, 3, 5)


def test_job_needs_a_recipe_set():
    with pytest.raises(InvalidError, match="No RecipeSets"):
        create_job([])


def test_recipe_set_needs_a_recipe():
    with pytest.raises(InvalidError, match="No Recipes"):
        RecipeSet([])


def test_recipe_set_needs_tasks_in_every_recipe(host):
    with pytest.raises(InvalidError, match="No Tasks"):
        RecipeSet([host, MachineRecipe()])


def test_recipe_set_contains_the_guests_after_their_host(host, guest):
    host.guests.append(guest)
    other = MachineRecipe()
    add_tasks(other, 1)

    recipeset = RecipeSet([host, other])

    assert recipeset.recipes == [host, guest, other]
    assert recipeset.ttasks == 6


def test_recipe_set_does_not_add_a_guest_twice(host, guest):
    host.guests.append(guest)

    assert RecipeSet([host, guest]).recipes == [host, guest]
