# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest
from passlib.handlers.sha2_crypt import sha512_crypt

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
