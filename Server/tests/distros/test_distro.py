# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import NotFoundError
from bkr.server.model import Distro, DistroTag, User

pytestmark = pytest.mark.usefixtures("activity_session")


@pytest.fixture
def user():
    return User(user_name="tagger")


@pytest.fixture
def stable():
    return DistroTag("STABLE")


@pytest.fixture
def distro(stable):
    return Distro(name="Fedora-44", _tags=[stable])


def activities(distro):
    return [
        (entry.user.user_name, entry.service, entry.action, entry.old_value, entry.new_value)
        for entry in distro.activity
    ]


def test_add_tag(distro, user):
    assert distro.add_tag(DistroTag("RELEASED"), user, "HTTP") is True

    assert distro.tags == ["STABLE", "RELEASED"]
    assert activities(distro) == [("tagger", "HTTP", "Added", None, "RELEASED")]


def test_add_tag_which_the_distro_has_changes_nothing(distro, stable, user):
    assert distro.add_tag(stable, user, "HTTP") is False

    assert distro.tags == ["STABLE"]
    assert activities(distro) == []


def test_remove_tag(distro, user):
    distro.remove_tag("STABLE", user, "XMLRPC")

    assert distro.tags == []
    assert activities(distro) == [("tagger", "XMLRPC", "Removed", "STABLE", None)]


def test_remove_tag_rejects_a_tag_which_the_distro_has_not(distro, user):
    with pytest.raises(NotFoundError, match="Distro Fedora-44 has no tag RELEASED"):
        distro.remove_tag("RELEASED", user, "HTTP")

    assert distro.tags == ["STABLE"]
    assert activities(distro) == []


def test_add_imported_tags_adds_only_the_missing_tags(distro, stable):
    distro.add_imported_tags([stable, DistroTag("RELEASED")])

    assert distro.tags == ["STABLE", "RELEASED"]
    assert activities(distro) == []
