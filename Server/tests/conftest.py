# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from unittest.mock import Mock

import pytest

from bkr.server.model import LabController


@pytest.fixture
def activity_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Record activity without a database"""
    monkeypatch.setattr("bkr.server.model.activity.session", Mock())


@pytest.fixture
def lab_controller() -> LabController:
    return LabController(fqdn="lab.example.com")
