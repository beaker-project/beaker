# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.model import Arch, OSMajor


@pytest.fixture
def osmajor() -> OSMajor:
    return OSMajor(osmajor="Fedora45")


@pytest.mark.parametrize(
    "arch",
    [pytest.param(None, id="all-arches"), pytest.param(Arch(arch="x86_64"), id="one-arch")],
)
def test_set_install_options(osmajor, arch):
    osmajor.set_install_options(arch, "one", "two", "three")

    options = osmajor.install_options_by_arch[arch]
    assert options.arch is arch
    assert (options.ks_meta, options.kernel_options, options.kernel_options_post) == (
        "one",
        "two",
        "three",
    )


def test_set_install_options_changes_the_existing_options(osmajor):
    osmajor.set_install_options(None, "one", "two", "three")
    options = osmajor.install_options_by_arch[None]

    osmajor.set_install_options(None, "four", "", "")

    assert osmajor.install_options_by_arch == {None: options}
    assert (options.ks_meta, options.kernel_options) == ("four", "")


def test_remove_install_options(osmajor):
    arch = Arch(arch="x86_64")
    osmajor.set_install_options(None, "one", "", "")
    osmajor.set_install_options(arch, "two", "", "")

    osmajor.remove_install_options(arch)

    assert list(osmajor.install_options_by_arch) == [None]
