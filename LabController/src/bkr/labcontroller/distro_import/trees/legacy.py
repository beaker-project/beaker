# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, find_known_repos
from bkr.labcontroller.distro_tree import ImportedTree


def find_first_path(url: str, paths: list[str]) -> str:
    """Return the first path which exists under the URL"""
    for path in paths:
        if url_exists(os.path.join(url, path)):
            return path
    raise BX("%s no kernel found" % url)


class LegacyTree(TreeStrategy):
    """RHEL and CentOS up to 4, .treeinfo has no `[images-*]` sections"""

    kernels = [
        "images/pxeboot/vmlinuz",
        "images/kernel.img",
        "ppc/ppc64/vmlinuz",
        "ppc/chrp/vmlinuz",
        # We don't support iSeries right now 'ppc/iSeries/vmlinux',
    ]
    initrds = [
        "images/pxeboot/initrd.img",
        "images/initrd.img",
        "ppc/ppc64/ramdisk.image.gz",
        "ppc/chrp/ramdisk.image.gz",
        # We don't support iSeries right now 'ppc/iSeries/ramdisk.image.gz',
    ]

    isos_path = "../ftp-isos/"

    def matches(self, treeinfo: Tparser) -> bool:
        return (
            super().matches(treeinfo)
            and treeinfo.get("general", "family").startswith(("Red Hat Enterprise Linux", "CentOS"))
            and int(treeinfo.get("general", "version").split(".")[0]) <= 4
        )

    def get_images(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return [
            {"type": "kernel", "path": find_first_path(treeinfo.url, self.kernels)},
            {"type": "initrd", "path": find_first_path(treeinfo.url, self.initrds)},
        ]

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        variant = tree["variant"]
        # ppc64 arch uses ppc for the repos
        arch = tree["arch"].replace("ppc64", "ppc")
        return find_known_repos(
            treeinfo.url,
            [
                (f"{variant}-debuginfo", "debug", "../debug"),
                (f"{variant}-debuginfo", "debug", f"../repo-debug-{variant}-{arch}"),
                (f"{variant}-optional-debuginfo", "debug", f"../optional/{arch}/debug"),
                (variant, "variant", f"../repo-{variant}-{arch}"),
                (variant, "variant", "."),
                (f"{variant}-optional", "optional", f"../../optional/{arch}/os"),
                ("VT", "addon", "VT"),
                ("Server", "addon", "Server"),
                ("Cluster", "addon", "Cluster"),
                ("ClusterStorage", "addon", "ClusterStorage"),
                ("Client", "addon", "Client"),
                ("Workstation", "addon", "Workstation"),
            ],
        )
