# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import ConflictError, InvalidError
from bkr.server.model import (
    EmailAddress,
    GuestRecipe,
    Job,
    MachineRecipe,
    Product,
    Recipe,
    RecipeSet,
    RecipeTask,
    RetentionTag,
    TaskStatus,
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


@pytest.fixture
def user() -> User:
    return User(user_name="owner")


@pytest.fixture
def scratch() -> RetentionTag:
    return RetentionTag(tag="scratch")


@pytest.fixture
def audit() -> RetentionTag:
    return RetentionTag(tag="audit", needs_product=True)


@pytest.fixture
def product() -> Product:
    return Product("Beaker")


@pytest.fixture
def job(host) -> Job:
    return create_job([RecipeSet([host])])


def changes(job: Job) -> list[tuple[str, str, str | None, str | None]]:
    return sorted(
        (entry.field_name, entry.action, entry.old_value, entry.new_value) for entry in job.activity
    )


def test_new_job_needs_a_product_for_a_tag_which_requires_it(host, user, audit):
    with pytest.raises(InvalidError, match="audit requires a product"):
        Job(owner=user, retention_tag=audit, recipesets=[RecipeSet([host])])


def test_new_job_rejects_a_product_for_a_tag_which_does_not_support_it(
    host, user, scratch, product
):
    with pytest.raises(InvalidError, match="scratch does not support a product"):
        Job(owner=user, retention_tag=scratch, product=product, recipesets=[RecipeSet([host])])


def test_new_job_keeps_each_cc_address_once(host, user, scratch):
    job = Job(
        owner=user,
        retention_tag=scratch,
        recipesets=[RecipeSet([host])],
        cc=[EmailAddress("one@example.com"), EmailAddress("one@example.com")],
    )

    assert job.cc == ["one@example.com"]


def test_set_retention_changes_the_tag_and_the_product(job, user, audit, product):
    job.set_retention(audit, product, user, "HTTP")

    assert (job.retention_tag, job.product) == (audit, product)
    assert changes(job) == [
        ("Product", "Changed", None, "Beaker"),
        ("Retention Tag", "Changed", "scratch", "audit"),
    ]


def test_set_retention_records_nothing_without_a_change(job, user):
    job.set_retention(job.retention_tag, None, user, "HTTP")

    assert changes(job) == []


def test_set_retention_changes_nothing_when_the_product_is_missing(job, user, audit):
    with pytest.raises(InvalidError, match="audit requires a product"):
        job.set_retention(audit, None, user, "HTTP")

    assert job.retention_tag.tag == "scratch"
    assert changes(job) == []


def test_set_whiteboard(job, user):
    job.set_whiteboard("new", user, "HTTP")
    job.set_whiteboard("new", user, "HTTP")

    assert job.whiteboard == "new"
    assert changes(job) == [("Whiteboard", "Changed", None, "new")]


def test_set_cc(job, user):
    job.set_cc([EmailAddress("one@example.com"), EmailAddress("two@example.com")], user, "HTTP")
    job.set_cc([EmailAddress("two@example.com")], user, "HTTP")

    assert job.cc == ["two@example.com"]
    assert changes(job) == [
        ("Cc", "Added", None, "one@example.com"),
        ("Cc", "Added", None, "two@example.com"),
        ("Cc", "Removed", "one@example.com", None),
    ]


def test_delete(job):
    job.status = TaskStatus.completed

    job.delete()

    assert job.is_deleted


def test_delete_refuses_a_running_job(job):
    job.status = TaskStatus.running

    with pytest.raises(InvalidError, match="Cannot delete running job"):
        job.delete()


def test_delete_refuses_a_deleted_job(job):
    job.status = TaskStatus.aborted
    job.delete()

    with pytest.raises(ConflictError, match="already been deleted"):
        job.delete()
