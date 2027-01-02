# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Iterator

import pytest

from bkr.inttest import data_setup, mail_capture_thread
from bkr.inttest.shared_connection import rolled_back_database, server_in_thread
from bkr.server.app import app
from bkr.server.database import session
from bkr.server.model import DistroTree, LabController


@pytest.fixture(scope="session")
def server_port(beaker_suite: None) -> Iterator[int]:
    with server_in_thread() as port:
        yield port


@pytest.fixture(autouse=True)
def rollback(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, server_port: int
) -> Iterator[None]:
    """Roll back everything the test and the server write to the database"""
    if request.node.get_closest_marker("real_commits"):
        yield
        return
    monkeypatch.setenv("BEAKER_SERVER_BASE_URL", f"http://localhost:{server_port}/")
    monkeypatch.setitem(app.config, "tg.url_domain", f"localhost:{server_port}")
    with rolled_back_database():
        yield
    mail_capture_thread.clear()


@pytest.fixture
def lab_controller(rollback: None) -> LabController:
    with session.begin():
        return data_setup.create_labcontroller()


@pytest.fixture
def distro_tree(lab_controller: LabController) -> DistroTree:
    """Distro tree available in lab_controller only"""
    with session.begin():
        return data_setup.create_distro_tree(lab_controllers=[lab_controller])
