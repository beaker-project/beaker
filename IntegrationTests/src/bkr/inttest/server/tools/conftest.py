# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest


@pytest.fixture(autouse=True)
def rollback() -> None:
    """Keep the commits, the commands run in another process"""
