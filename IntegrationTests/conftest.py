# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import os

import pytest

os.environ.setdefault("BEAKER_CONFIG_FILE", "server-test.cfg")


@pytest.fixture(scope="session", autouse=True)
def beaker_suite():
    from bkr.inttest import setup_package, teardown_package

    setup_package()
    yield
    teardown_package()
