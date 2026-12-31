# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import DefaultRetentionTag, RetentionTag


def test_set_expire_in_days_rejects_a_negative_number():
    retention_tag = RetentionTag(tag="scratch", expire_in_days=30)

    with pytest.raises(InvalidError, match="-1 days"):
        retention_tag.set_expire_in_days(-1)

    assert retention_tag.expire_in_days == 30


def test_new_retention_tag_rejects_a_negative_number_of_days():
    with pytest.raises(InvalidError, match="-1 days"):
        RetentionTag(tag="scratch", expire_in_days=-1)


def test_change_default_retention_tag():
    default = DefaultRetentionTag(RetentionTag(tag="scratch"))
    other = RetentionTag(tag="60days")

    default.change(other)

    assert default.retention_tag is other


def test_change_default_retention_tag_rejects_a_tag_which_requires_a_product():
    scratch = RetentionTag(tag="scratch")
    default = DefaultRetentionTag(scratch)

    with pytest.raises(InvalidError, match="audit requires a product"):
        default.change(RetentionTag(tag="audit", needs_product=True))

    assert default.retention_tag is scratch


def test_new_default_retention_tag_rejects_a_tag_which_requires_a_product():
    with pytest.raises(InvalidError, match="audit requires a product"):
        DefaultRetentionTag(RetentionTag(tag="audit", needs_product=True))
