# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.treeinfo import TreeMetadata
from bkr.labcontroller.distro_tree import ImportedTree


def find_known_repos(url: str, known_repos: list[tuple[str, str, str]]) -> list[dict[str, str]]:
    """Return the repos which exist, from tuples of repoid, type and path relative to the URL"""
    return [
        {"repoid": repoid, "type": repo_type, "path": path}
        for repoid, repo_type, path in known_repos
        if url_exists(os.path.join(url, path, "repodata"))
    ]


class TreeStrategy:
    """What differs between distros when a tree is imported from .treeinfo"""

    # This is a best guess for the relative iso path
    # for RHEL and Fedora trees
    isos_path = "../iso/"

    # Whether the repos of the compose are added to the tree
    uses_compose_repos = True

    def find_repos(self, treeinfo: TreeMetadata, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos of the tree"""
        return []

    def find_common_repos(self, treeinfo: TreeMetadata, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos next to the tree, used when there are no repos from a compose"""
        return find_known_repos(treeinfo.url, [("debuginfo", "debug", "../debug")])
