# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import NamedTuple

import pytest

from bkr.server.model import LabController
from bkr.server.needpropertyxml import XmlHost


class Flavor(NamedTuple):
    disk: int
    ram: int
    vcpus: int


SMALL = Flavor(disk=10, ram=512, vcpus=1)
MEDIUM = Flavor(disk=15, ram=1024, vcpus=1)
LARGE = Flavor(disk=20, ram=2048, vcpus=2)


def filter_flavors(requirements, flavors):
    host = XmlHost.from_string(f"<hostRequires>{requirements}</hostRequires>")
    return host.filter_openstack_flavors(flavors, LabController(fqdn="lab.example.com"))


def test_flavor_without_a_disk_is_excluded():
    no_disk = Flavor(disk=0, ram=256, vcpus=1)

    assert filter_flavors("", [no_disk, SMALL]) == [SMALL]


@pytest.mark.parametrize(
    "requirement",
    [
        '<labcontroller value="lab.example.com"/>',
        '<hypervisor value="KVM"/>',
        '<system_type value="Machine"/>',
        '<system><arch value="x86_64"/></system>',
        '<system><arch value="i386"/></system>',
    ],
)
def test_requirement_which_every_instance_meets_keeps_the_flavor(requirement):
    assert filter_flavors(requirement, [SMALL]) == [SMALL]


@pytest.mark.parametrize(
    "requirement",
    [
        '<system><serial value="123"/></system>',
        '<labcontroller op="!=" value="lab.example.com"/>',
        '<labcontroller op="like" value="%example%"/>',
        '<hypervisor op="!=" value="KVM"/>',
        '<hypervisor value=""/>',
        '<system_type value="Prototype"/>',
        '<disk><model value="Oceanfence Velocipenguin"/></disk>',
        '<system><arch value="ia64"/></system>',
    ],
)
def test_requirement_which_no_instance_meets_excludes_the_flavor(requirement):
    assert filter_flavors(requirement, [SMALL]) == []


@pytest.mark.parametrize(
    "requirement",
    [
        '<memory op="&gt;" value="1000"/>',
        '<cpu><processors op="&gt;" value="1"/></cpu>',
        '<cpu><cores op="&gt;" value="1"/></cpu>',
        '<disk><size op="&gt;" value="15"/></disk>',
    ],
)
def test_size_requirement_excludes_smaller_flavors(requirement):
    assert filter_flavors(requirement, [SMALL, LARGE]) == [LARGE]


def test_or_keeps_flavors_which_meet_one_requirement():
    requirements = '<or><memory value="512"/><memory value="2048"/></or>'

    assert filter_flavors(requirements, [SMALL, MEDIUM, LARGE]) == [SMALL, LARGE]


def test_and_keeps_flavors_which_meet_all_requirements():
    requirements = '<and><cpu><cores value="1"/></cpu><memory value="512"/></and>'

    assert filter_flavors(requirements, [SMALL, MEDIUM, LARGE]) == [SMALL]


def test_not_excludes_flavors_which_meet_the_requirement():
    requirements = '<not><memory op="&lt;" value="2048"/></not>'

    assert filter_flavors(requirements, [SMALL, LARGE]) == [LARGE]


def test_not_pool_keeps_the_flavor():
    assert filter_flavors('<not><pool value="somepool"/></not>', [SMALL]) == [SMALL]
