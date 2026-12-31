# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import uuid

from bkr.labcontroller.distro_import.base import IncompleteTree
from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy
from bkr.labcontroller.distro_tree import ImportedTree

try:
    import dnf
except ImportError:
    dnf = None


class RhvhTree(TreeStrategy):
    """RHVH 4, installed from an image inside an RPM"""

    def matches(self, treeinfo: Tparser) -> bool:
        return treeinfo.get("general", "family", "") == "RHVH"

    def extend_tree(self, treeinfo: Tparser, tree: ImportedTree) -> None:
        kernel_options = tree.get("kernel_options") or ""
        tree["kernel_options"] = f"{kernel_options} inst.stage2={treeinfo.url}"
        image_rpm = self.find_image_rpm(treeinfo.url)
        ks_meta = tree.get("ks_meta") or ""
        # RHVH assumes that installation is happening based on 'inst.ks' on kernel cmdline
        tree["ks_meta"] = f"{ks_meta} autopart_type=thinp liveimg={image_rpm} ks_keyword=inst.ks"

    def find_image_rpm(self, url: str) -> str:
        """Return the path of the RPM with the image"""
        if dnf is None:
            raise ImportError("dnf module is required for RHVH imports")
        base = dnf.Base()
        base.repos.add_new_repo(uuid.uuid4().hex, base.conf, baseurl=[url])
        base.fill_sack(load_system_repo=False)
        pkgs = base.sack.query().filter(name="redhat-virtualization-host-image-update").run()
        if not pkgs:
            raise IncompleteTree("Could not find a valid RHVH rpm")
        return pkgs[0].relativepath

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return []
