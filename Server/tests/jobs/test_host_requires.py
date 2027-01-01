# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.core.errors import InvalidError
from bkr.server.model import HostRequires, MachineRecipe


# https://bugzilla.redhat.com/show_bug.cgi?id=1122659
def test_host_requires_is_the_machine_system_type_by_default():
    recipe = MachineRecipe()

    assert recipe.host_requires == '<hostRequires><system_type value="Machine"/></hostRequires>'


# https://bugzilla.redhat.com/show_bug.cgi?id=1122659
def test_host_requires_adds_the_machine_system_type():
    recipe = MachineRecipe()

    recipe.set_host_requires(HostRequires('<hostRequires><hostname value="blorp"/></hostRequires>'))

    assert recipe.host_requires == (
        '<hostRequires><hostname value="blorp"/><system_type value="Machine"/></hostRequires>'
    )


# https://bugzilla.redhat.com/show_bug.cgi?id=1302950
@pytest.mark.parametrize(
    "host_requires",
    [
        pytest.param(
            '<hostRequires><system_type value="Prototype"/></hostRequires>', id="system_type"
        ),
        pytest.param(
            '<hostRequires><and><system_type value="Prototype"/></and></hostRequires>',
            id="nested system_type",
        ),
        pytest.param(
            "<hostRequires><and><system>"
            '<type op="=" value="Resource"/>'
            "</system></and></hostRequires>",
            id="system/type",
        ),
    ],
)
def test_host_requires_keeps_the_given_system_type(host_requires):
    recipe = MachineRecipe()

    recipe.set_host_requires(HostRequires(host_requires))

    assert recipe.host_requires == host_requires


def test_host_requires_rejects_malformed_xml():
    with pytest.raises(InvalidError, match="Error in hostRequires"):
        HostRequires("<hostRequires>")


def test_host_requires_for_system():
    assert HostRequires.for_system("a.example.com").xml == '<hostRequires force="a.example.com"/>'


def test_host_requires_for_lab():
    assert HostRequires.for_lab("lab.example.com").xml == (
        '<hostRequires><labcontroller op="=" value="lab.example.com"/>'
        '<system_type op="=" value="Machine"/></hostRequires>'
    )
