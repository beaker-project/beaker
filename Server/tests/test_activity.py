# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging

import pytest

from bkr.server.model import Group


@pytest.mark.usefixtures("activity_session")
def test_record_activity_logs_every_field(caplog):
    caplog.set_level(logging.DEBUG, logger="bkr.server.model.activity")
    group = Group(group_name="beakerdevs", display_name="Beaker Developers")

    group.record_activity(service="TEST", field="Name", action="Changed", old="a", new="b")

    assert caplog.messages == [
        (
            "Tentative GroupActivity: object_id=None, service='TEST', field='Name', "
            "action='Changed', old='a', new='b', user=None"
        )
    ]
