# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, find_known_repos
from bkr.labcontroller.distro_tree import ImportedTree


class Rhel5Tree(TreeStrategy):
    """RHEL 5 and all CentOS releases from 5 onwards, without repo info

    [general]
    family = Red Hat Enterprise Linux Server
    timestamp = 1209596791.91
    totaldiscs = 1
    version = 5.2
    discnum = 1
    label = RELEASED
    packagedir = Server
    arch = ppc

    [images-ppc64]
    kernel = ppc/ppc64/vmlinuz
    initrd = ppc/ppc64/ramdisk.image.gz
    zimage = images/netboot/ppc64.img

    [stage2]
    instimage = images/minstg2.img
    mainimage = images/stage2.img

    """

    def matches(self, treeinfo: Tparser) -> bool:
        return (
            super().matches(treeinfo)
            and treeinfo.has_section_startswith("images-")
            and not treeinfo.has_option("general", "repository")
            and not treeinfo.has_section_startswith("variant-")
            and not treeinfo.has_section_startswith("addon-")
            and "Fedora" not in treeinfo.get("general", "family")
        )

    def get_arch(self, treeinfo: Tparser) -> str:
        arch = super().get_arch(treeinfo)
        # .treeinfo for RHEL5 incorrectly reports ppc when it should report ppc64
        return "ppc64" if arch == "ppc" else arch

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return find_known_repos(
            treeinfo.url,
            [
                ("VT", "addon", "VT"),
                ("Server", "addon", "Server"),
                ("Cluster", "addon", "Cluster"),
                ("ClusterStorage", "addon", "ClusterStorage"),
                ("Client", "addon", "Client"),
                ("Workstation", "addon", "Workstation"),
                ("distro", "distro", "."),
            ],
        )
