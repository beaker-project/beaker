# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime, timedelta

import pytest
from passlib.handlers.sha2_crypt import sha512_crypt

from bkr.common.helpers import utcnow
from bkr.server.model import User


def test_user_rejects_a_common_root_password():
    user = User(user_name="user")

    with pytest.raises(ValueError, match="easy to guess"):
        user.root_password = "password"


def test_root_password_is_hashed_with_sha512():
    user = User(user_name="user")

    user.root_password = "gyfrinachol"

    assert user.root_password.startswith("$6$")
    assert "rounds=" not in user.root_password
    assert sha512_crypt.verify("gyfrinachol", user.root_password)


@pytest.mark.parametrize(
    "password_hash",
    [
        pytest.param("$1$NaCl$O34mAzBXtER6obhoIodu8.", id="md5"),
        pytest.param("$6$salt$IxDD3jeSOb5eB1CX5LBsqZ", id="sha512"),
        pytest.param("$6$rounds=10000$salt$IxDD3jeSOb5eB1CX5LBsqZ", id="sha512-rounds"),
        pytest.param("$y$j9T$salt$IxDD3jeSOb5eB1CX5LBsqZ", id="yescrypt"),
        pytest.param("$2b$12$IxDD3jeSOb5eB1CX5LBsqZ", id="bcrypt"),
    ],
)
def test_root_password_hash_is_not_changed(password_hash):
    user = User(user_name="user")

    user.root_password = password_hash

    assert user.root_password == password_hash


@pytest.mark.parametrize(
    ("validity_days", "expected"),
    [
        pytest.param(90, datetime(2026, 4, 1), id="valid-for-90-days"),
        pytest.param(0, None, id="zero"),
        pytest.param(None, None, id="not-set"),
    ],
)
def test_root_password_expiry(validity_days, expected):
    user = User(user_name="user")
    user.root_password = "gyfrinachol"
    user.rootpw_changed = datetime(2026, 1, 1)

    assert user.root_password_expiry(validity_days) == expected


@pytest.mark.parametrize(
    ("age", "expired"),
    [
        pytest.param(timedelta(days=89), False, id="valid"),
        pytest.param(timedelta(days=91), True, id="expired"),
    ],
)
def test_is_root_password_expired(age, expired):
    user = User(user_name="user")
    user.root_password = "gyfrinachol"
    user.rootpw_changed = utcnow() - age

    assert user.is_root_password_expired(90) is expired


def test_user_without_root_password_has_no_expiry():
    assert User(user_name="user").root_password_expiry(90) is None


# https://bugzilla.redhat.com/show_bug.cgi?id=1121748
@pytest.mark.parametrize(
    "user_name",
    [
        pytest.param("  leadingspace", id="leading"),
        pytest.param("trailingspace  ", id="trailing"),
        pytest.param("extra  space", id="double"),
        pytest.param("extra\t tab", id="tab"),
    ],
)
def test_user_name_rejects_unnormalized_whitespace(user_name):
    with pytest.raises(ValueError, match="unnormalized whitespace"):
        User(user_name=user_name)
