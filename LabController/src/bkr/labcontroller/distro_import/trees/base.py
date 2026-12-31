# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.parser import Tparser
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

    def matches(self, treeinfo: Tparser) -> bool:
        """Return whether this strategy can import the tree"""
        return all(treeinfo.get("general", key, "") for key in ("family", "version", "arch"))

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos of the tree"""
        return []

    def find_common_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos next to the tree, used when there is no .composeinfo"""
        return find_known_repos(treeinfo.url, [("debuginfo", "debug", "../debug")])

    def get_images(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the install images of the tree"""
        section = f"images-{tree['arch']}"
        return [
            {"type": "kernel", "path": treeinfo.get(section, "kernel")},
            {"type": "initrd", "path": treeinfo.get(section, "initrd")},
        ]
