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


def get_addon_repos(treeinfo: Tparser, section: str) -> list[dict[str, str]]:
    """Return the repos of the addons listed in the section"""
    repos = []
    for addon in treeinfo.get(section, "addons", "").split(","):
        path = treeinfo.get(f"addon-{addon}", "repository", "")
        if path:
            repos.append({"repoid": addon, "type": "addon", "path": path})
    return repos


class TreeStrategy:
    """What differs between distros when a tree is imported from .treeinfo"""

    # This is a best guess for the relative iso path
    # for RHEL5/6/7 and Fedora trees
    isos_path = "../iso/"

    def matches(self, treeinfo: Tparser) -> bool:
        """Return whether this strategy can import the tree"""
        return all(treeinfo.get("general", key, "") for key in ("family", "version", "arch"))

    def get_arch(self, treeinfo: Tparser) -> str:
        """Return the arch of the tree"""
        return treeinfo.get("general", "arch")

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos of the tree"""
        raise NotImplementedError

    def find_common_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the repos next to the tree, used when there is no .composeinfo"""
        arch = tree["arch"]
        return find_known_repos(
            treeinfo.url,
            [
                ("debuginfo", "debug", "../debug"),
                ("optional-debuginfo", "debug", f"../../optional/{arch}/debug"),
                ("optional", "optional", f"../../optional/{arch}/os"),
            ],
        )

    def get_images(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        """Return the install images of the tree"""
        section = f"images-{tree['arch']}"
        return [
            {"type": "kernel", "path": treeinfo.get(section, "kernel")},
            {"type": "initrd", "path": treeinfo.get(section, "initrd")},
        ]

    def extend_tree(self, treeinfo: Tparser, tree: ImportedTree) -> None:
        """Change the tree before it is sent to the server"""
