# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy
from bkr.labcontroller.distro_tree import ImportedTree


class Rhel7Tree(TreeStrategy):
    """RHEL 7 GA, addons are listed in `variants` of the main `[variant-*]` section"""

    def matches(self, treeinfo: Tparser) -> bool:
        return (
            super().matches(treeinfo)
            and not treeinfo.has_option("general", "addons")
            and treeinfo.has_section_startswith("variant-")
        )

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        repos = []
        for addon in treeinfo.get(f"variant-{tree['variant']}", "variants", "").split(","):
            section = f"variant-{addon}"
            path = treeinfo.get(section, "repository", "")
            # The type should be self-evident, but let's double check
            if treeinfo.get(section, "type", "") == "addon" and path:
                repos.append({"repoid": treeinfo.get(section, "id"), "type": "addon", "path": path})
        return repos
