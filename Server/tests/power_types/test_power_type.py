# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import PowerType


def test_new_power_type_rejects_an_empty_name():
    with pytest.raises(InvalidError, match="name"):
        PowerType("")
