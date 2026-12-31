# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.model import User


def test_user_rejects_a_common_root_password():
    user = User(user_name="user")

    with pytest.raises(ValueError, match="easy to guess"):
        user.root_password = "password"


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
