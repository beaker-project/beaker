# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest
from sqlalchemy.exc import IntegrityError

from bkr.server.core.errors import ConflictError
from bkr.server.database import raise_on_duplicate


def test_raise_on_duplicate_raises_the_given_error():
    duplicate = IntegrityError("INSERT", {}, Exception(1062, "Duplicate entry"))

    with (
        pytest.raises(ConflictError, match="already exists"),
        raise_on_duplicate(ConflictError("ilo already exists")),
    ):
        raise duplicate


def test_raise_on_duplicate_keeps_other_database_errors():
    missing_parent = IntegrityError("INSERT", {}, Exception(1452, "Cannot add a child row"))

    with (
        pytest.raises(IntegrityError) as caught,
        raise_on_duplicate(ConflictError("ilo already exists")),
    ):
        raise missing_parent

    assert caught.value is missing_parent
