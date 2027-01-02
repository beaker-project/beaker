# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import uuid

import netaddr
import pytest

from bkr.common.helpers import utcnow
from bkr.server.model import MachineRecipe, VirtResource


@pytest.fixture
def resource():
    return VirtResource(
        instance_id=uuid.uuid4(),
        network_id=uuid.uuid4(),
        subnet_id=uuid.uuid4(),
        router_id=uuid.uuid4(),
        floating_ip=netaddr.IPAddress("192.0.2.1"),
        recipe=MachineRecipe(),
    )


@pytest.mark.parametrize(
    "field", ["instance_id", "network_id", "subnet_id", "router_id", "floating_ip"]
)
def test_release_warns_about_leftover_resources(resource, caplog, field):
    resource.release()
    assert str(getattr(resource, field)) in caplog.text


def test_release_is_silent_when_the_instance_is_deleted(resource, caplog):
    resource.instance_deleted = utcnow()
    resource.release()
    assert not caplog.records
