# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import RetentionTag


def test_set_expire_in_days_rejects_a_negative_number():
    retention_tag = RetentionTag(tag="scratch", expire_in_days=30)

    with pytest.raises(InvalidError, match="-1 days"):
        retention_tag.set_expire_in_days(-1)

    assert retention_tag.expire_in_days == 30


def test_new_retention_tag_rejects_a_negative_number_of_days():
    with pytest.raises(InvalidError, match="-1 days"):
        RetentionTag(tag="scratch", expire_in_days=-1)
