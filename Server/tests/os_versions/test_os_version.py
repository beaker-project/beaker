# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.model import Arch, OSMajor, OSVersion


def test_add_arches_adds_only_the_missing_arches():
    x86_64, aarch64 = Arch("x86_64"), Arch("aarch64")
    osversion = OSVersion(OSMajor("Fedora44"), "0", arches=[x86_64])

    osversion.add_arches([aarch64, x86_64, aarch64])

    assert osversion.arches == [x86_64, aarch64]
