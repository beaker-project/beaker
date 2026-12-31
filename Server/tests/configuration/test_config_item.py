# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import timedelta

import pytest

from bkr.common.helpers import utcnow
from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.model import ConfigItem, User


@pytest.fixture
def user():
    return User(user_name="admin")


@pytest.mark.parametrize(
    ("numeric", "value"),
    [
        pytest.param(True, 2**31 - 1, id="largest-integer"),
        pytest.param(True, None, id="no-integer"),
        pytest.param(False, "x" * (2**16 - 1), id="longest-string"),
        pytest.param(False, None, id="no-string"),
    ],
)
def test_set_value(user, numeric, value):
    item = ConfigItem(name="setting", numeric=numeric)

    new_value = item.set_value(value, user)

    assert (new_value.value, new_value.user) == (value, user)
    assert new_value in (item.int_values if numeric else item.string_values)


@pytest.mark.parametrize(
    ("numeric", "value", "message"),
    [
        pytest.param(True, 2**31, "must be an integer between", id="integer-too-large"),
        pytest.param(True, -(2**31), "must be an integer between", id="integer-too-small"),
        pytest.param(True, "1", "must be an integer between", id="string-for-integer"),
        pytest.param(False, 1, "must be a string", id="integer-for-string"),
        pytest.param(False, "é" * 2**15, "must be at most 65535 bytes", id="string-too-long"),
    ],
)
def test_set_value_rejects_an_invalid_value(user, numeric, value, message):
    item = ConfigItem(name="setting", numeric=numeric)

    with pytest.raises(InvalidError, match=message):
        item.set_value(value, user)

    assert item.int_values == item.string_values == []


def test_set_value_rejects_a_time_in_the_past(user):
    item = ConfigItem(name="setting")

    with pytest.raises(InvalidError, match="in the past"):
        item.set_value("new", user, utcnow() - timedelta(days=1))


def test_remove_value_which_is_not_in_effect_yet(user):
    item = ConfigItem(name="setting")
    item.set_value("new", user, utcnow() + timedelta(days=1)).id = 7

    item.remove_value(7)

    assert item.string_values == []


def test_remove_value_rejects_a_value_in_effect(user):
    item = ConfigItem(name="setting")
    value = item.set_value("old", user)
    value.id = 7
    value.valid_from = utcnow() - timedelta(days=1)

    with pytest.raises(InvalidError, match="already in effect"):
        item.remove_value(7)

    assert item.string_values == [value]


def test_remove_value_rejects_an_unknown_id(user):
    item = ConfigItem(name="setting")
    item.set_value("new", user).id = 7

    with pytest.raises(NotFoundError, match="Setting setting has no value with id 8"):
        item.remove_value(8)


def test_read_only_setting_cannot_be_changed(user):
    item = ConfigItem(name="setting")
    item.set_value("new", user, utcnow() + timedelta(days=1)).id = 7
    item.readonly = True

    with pytest.raises(InvalidError, match="Setting setting is read-only"):
        item.set_value("other", user)
    with pytest.raises(InvalidError, match="Setting setting is read-only"):
        item.remove_value(7)


def test_current_value_is_the_newest_one_in_effect(user):
    item = ConfigItem(name="setting")
    now = utcnow()
    for value, hours in (("old", -2), ("new", -1), ("later", 2), ("soon", 1)):
        item.set_value(value, user).valid_from = now + timedelta(hours=hours)

    assert item.current_value() == "new"
    next_value = item.next_value()
    assert next_value is not None
    assert next_value.value == "soon"


def test_current_value_is_the_last_one_set_at_the_same_time(user):
    item = ConfigItem(name="setting")
    now = utcnow()
    for value in ("first", "second"):
        item.set_value(value, user).valid_from = now

    assert item.current_value() == "second"


def test_values_which_were_never_set():
    item = ConfigItem(name="setting")

    assert item.current_value() is None
    assert item.current_value("default") == "default"
    assert item.next_value() is None
