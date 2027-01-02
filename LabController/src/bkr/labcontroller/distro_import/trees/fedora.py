# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.labcontroller.distro_import.treeinfo import TreeMetadata
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, find_known_repos
from bkr.labcontroller.distro_tree import ImportedTree


class FedoraTree(TreeStrategy):
    """Fedora, with `Fedora` in the repoids"""

    uses_compose_repos = False

    def find_repos(self, treeinfo: TreeMetadata, tree: ImportedTree) -> list[dict[str, str]]:
        return find_known_repos(
            treeinfo.url,
            [
                ("Fedora", "variant", "."),
                ("Fedora-Everything", "fedora", f"../../../Everything/{tree['arch']}/os"),
            ],
        )

    def find_common_repos(self, treeinfo: TreeMetadata, tree: ImportedTree) -> list[dict[str, str]]:
        return find_known_repos(treeinfo.url, [("Fedora-debuginfo", "debug", "../debug")])
