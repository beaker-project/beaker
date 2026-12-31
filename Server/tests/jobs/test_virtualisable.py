# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.needpropertyxml import XmlHost


@pytest.mark.parametrize(
    "requirement",
    [
        '<labcontroller value="anything"/>',
        '<hypervisor value="KVM"/>',
        '<system_type value="Machine"/>',
        '<memory op="&gt;" value="1000"/>',
        '<cpu><processors op="&gt;" value="1"/></cpu>',
        '<cpu><cores op="&gt;" value="1"/></cpu>',
        '<disk><size op="&gt;" value="15"/></disk>',
        '<system><arch value="x86_64"/></system>',
        '<system><arch value="i386"/></system>',
        '<not><pool value="somepool"/></not>',
    ],
)
def test_requirement_which_openstack_can_meet_is_virtualisable(requirement):
    host = XmlHost.from_string(f"<hostRequires>{requirement}</hostRequires>")

    assert host.virtualisable() is True


@pytest.mark.parametrize(
    "requirement",
    [
        '<system><serial value="123"/></system>',
        '<hypervisor op="!=" value="KVM"/>',
        '<hypervisor value=""/>',
        '<system_type value="Prototype"/>',
        '<disk><model value="Oceanfence Velocipenguin"/></disk>',
        '<system><arch value="ia64"/></system>',
    ],
)
def test_requirement_which_openstack_cannot_meet_is_not_virtualisable(requirement):
    host = XmlHost.from_string(f"<hostRequires>{requirement}</hostRequires>")

    assert host.virtualisable() is False


def test_or_is_virtualisable_when_one_requirement_is():
    host = XmlHost.from_string("""
        <hostRequires>
            <or>
                <memory value="512"/>
                <disk><model value="Oceanfence Velocipenguin"/></disk>
            </or>
        </hostRequires>
        """)

    assert host.virtualisable() is True


def test_and_is_not_virtualisable_when_one_requirement_is_not():
    host = XmlHost.from_string("""
        <hostRequires>
            <and>
                <memory value="512"/>
                <disk><model value="Oceanfence Velocipenguin"/></disk>
            </and>
        </hostRequires>
        """)

    assert host.virtualisable() is False
