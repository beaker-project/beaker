# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.bexceptions import BeakerException
from bkr.server.model import Group, GroupMembershipType, User

pytestmark = pytest.mark.usefixtures("activity_session")


@pytest.fixture
def group():
    return Group(group_name="beakerdevs", display_name="Beaker Developers")


def test_set_name_changes_the_name(group):
    group.set_name(None, "TEST", "beakerteam")

    assert group.group_name == "beakerteam"


def test_set_name_keeps_the_display_name(group):
    group.set_name(None, "TEST", "beakerteam")

    assert group.display_name == "Beaker Developers"


def test_set_name_records_the_change(group):
    group.set_name(None, "TEST", "beakerteam")

    (activity,) = group.activity
    assert activity.user is None
    assert activity.service == "TEST"
    assert activity.action == "Changed"
    assert activity.field_name == "Name"
    assert activity.old_value == "beakerdevs"
    assert activity.new_value == "beakerteam"


def test_set_name_does_not_record_the_same_name(group):
    group.set_name(None, "TEST", "beakerdevs")

    assert group.activity == []


@pytest.mark.parametrize("group_name", ["admin", "lab_controller"])
def test_set_name_rejects_a_protected_group(group_name):
    group = Group(group_name=group_name, display_name="Protected group")

    with pytest.raises(BeakerException, match="Cannot rename protected group"):
        group.set_name(None, "TEST", "bad_rename")

    assert group.group_name == group_name


def test_set_display_name_changes_the_display_name(group):
    group.set_display_name(None, "TEST", "Beaker Team")

    assert group.display_name == "Beaker Team"


def test_set_display_name_keeps_the_name(group):
    group.set_display_name(None, "TEST", "Beaker Team")

    assert group.group_name == "beakerdevs"


def test_set_display_name_records_the_change(group):
    group.set_display_name(None, "TEST", "Beaker Team")

    (activity,) = group.activity
    assert activity.user is None
    assert activity.service == "TEST"
    assert activity.action == "Changed"
    assert activity.field_name == "Display Name"
    assert activity.old_value == "Beaker Developers"
    assert activity.new_value == "Beaker Team"


def test_set_display_name_does_not_record_the_same_display_name(group):
    group.set_display_name(None, "TEST", "Beaker Developers")

    assert group.activity == []


@pytest.mark.parametrize("group_name", ["admin", "lab_controller"])
def test_set_display_name_accepts_a_protected_group(group_name):
    group = Group(group_name=group_name, display_name="Protected group")

    group.set_display_name(None, "TEST", "New display name")

    assert group.display_name == "New display name"


@pytest.mark.parametrize(
    ("group_name", "protected"),
    [("admin", True), ("lab_controller", True), ("beakerdevs", False)],
)
def test_only_predefined_groups_are_protected(group_name, protected):
    group = Group(group_name=group_name, display_name="Group")

    assert group.is_protected_group() is protected


# https://bugzilla.redhat.com/show_bug.cgi?id=1220610
def test_normal_group_does_not_exclude_users():
    group = Group(
        group_name="group", display_name="Group", membership_type=GroupMembershipType.normal
    )

    with pytest.raises(RuntimeError, match="Cannot exclude users from normal groups"):
        group.exclude_user(User(user_name="user"))
