# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest


@pytest.fixture(scope="package", autouse=True)
def server_unit_suite():
    from bkr.server.tests import setup_package

    setup_package()
    yield
