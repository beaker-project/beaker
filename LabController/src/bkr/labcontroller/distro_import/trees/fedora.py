# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, find_known_repos
from bkr.labcontroller.distro_tree import ImportedTree


class FedoraTree(TreeStrategy):
    """Fedora, with `Fedora` in the repoids"""

    def matches(self, treeinfo: Tparser) -> bool:
        return super().matches(treeinfo) and treeinfo.get("general", "family").startswith("Fedora")

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return find_known_repos(
            treeinfo.url,
            [
                ("Fedora", "variant", "."),
                ("Fedora-Everything", "fedora", f"../../../Everything/{tree['arch']}/os"),
            ],
        )

    def find_common_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return find_known_repos(treeinfo.url, [("Fedora-debuginfo", "debug", "../debug")])
