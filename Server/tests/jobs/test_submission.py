# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import timedelta
from unittest.mock import Mock

import pytest

from bkr.common.helpers import utcnow
from bkr.server.configuration.repository import ConfigItemRepository
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.jobs.submission import create_job
from bkr.server.model import ConfigItem, MachineRecipe, RecipeSet, RecipeTask, RetentionTag, User
from bkr.server.retention_tags.repository import RetentionTagRepository


@pytest.fixture
def default_tag(monkeypatch: pytest.MonkeyPatch) -> RetentionTag:
    tag = RetentionTag(tag="scratch")
    monkeypatch.setattr(RetentionTagRepository, "get_default", Mock(return_value=tag))
    validity = ConfigItem(name="root_password_validity", numeric=True)
    validity.set_value(30, User(user_name="admin"))
    monkeypatch.setattr(ConfigItemRepository, "get_by_name", Mock(return_value=validity))
    return tag


@pytest.fixture
def expired_user() -> User:
    user = User(user_name="expired")
    user.root_password = "gyfrinachol"
    user.rootpw_changed = utcnow() - timedelta(days=31)
    return user


@pytest.fixture
def recipesets() -> list[RecipeSet]:
    recipe = MachineRecipe()
    recipe.add_task(RecipeTask(name="/distribution/check-install"))
    return [RecipeSet([recipe])]


def test_create_job_uses_the_default_retention_tag(default_tag, recipesets):
    submitter = User(user_name="submitter")
    owner = User(user_name="owner")

    job = create_job(Mock(), submitter, owner, recipesets)

    assert (job.submitter, job.owner, job.retention_tag) == (submitter, owner, default_tag)


def test_create_job_keeps_the_given_retention_tag(default_tag, recipesets):
    user = User(user_name="user")
    tag = RetentionTag(tag="audit")

    assert create_job(Mock(), user, user, recipesets, retention_tag=tag).retention_tag is tag


def test_create_job_rejects_a_submitter_with_an_expired_root_password(
    default_tag, recipesets, expired_user
):
    with pytest.raises(InvalidError, match="root password has expired"):
        create_job(Mock(), expired_user, User(user_name="owner"), recipesets)


def test_create_job_needs_the_root_password_validity_setting(
    default_tag, recipesets, expired_user, monkeypatch
):
    monkeypatch.setattr(ConfigItemRepository, "get_by_name", Mock(return_value=None))

    with pytest.raises(NotFoundError, match="root_password_validity does not exist"):
        create_job(Mock(), expired_user, expired_user, recipesets)


def test_create_job_ignores_the_root_password_of_the_owner(default_tag, recipesets, expired_user):
    job = create_job(Mock(), User(user_name="submitter"), expired_user, recipesets)

    assert job.owner is expired_user
