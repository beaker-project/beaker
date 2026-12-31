# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import copy
import logging
import os

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import Importer, url_exists
from bkr.labcontroller.distro_import.composeinfo import (
    ComposeMetadata,
    ComposeTree,
    read_composeinfo,
)
from bkr.labcontroller.distro_import.scheduler import SchedulerProxy
from bkr.labcontroller.distro_import.trees.importer import find_tree_importer
from bkr.labcontroller.distro_tree import ImportedTree


class ComposeInfo(Importer):
    """Import all installable trees of a compose"""

    distro_trees: list[ImportedTree]
    scheduler: SchedulerProxy

    def __init__(self, compose: ComposeMetadata):
        self.compose = compose

    def run_jobs(self):
        """
        Run a job with the newly imported distro_trees
        """
        arches = []
        variants = []
        for distro_tree in self.distro_trees:
            arches.append(distro_tree["arch"])
            variants.append(distro_tree["variant"])
            name = distro_tree["name"]
            tags = distro_tree.get("tags", [])
            osversion = "%s.%s" % (distro_tree["osmajor"], distro_tree["osminor"])
        self.scheduler.run_distro_test_job(
            name=name,
            tags=tags,
            osversion=osversion,
            arches=list(set(arches)),
            variants=list(set(variants)),
        )

    def find_repos(self, tree: ComposeTree) -> list[dict[str, str]]:
        """Return the repos of the compose which exist, with paths relative to the tree"""
        repos = []
        for repo in tree.repos:
            if url_exists(os.path.join(self.compose.url, repo.path, "repodata")):
                path = os.path.join(tree.path_to_compose, repo.path)
                repos.append({"repoid": repo.repoid, "type": repo.type, "path": path})
            else:
                logging.warning("%s repo found in the compose but does not exist", repo.repoid)
        return repos

    def import_tree(self, tree: ComposeTree, urls: list[str]) -> None:
        """Import one tree, or skip it if it has no install images"""
        url = os.path.join(self.compose.url, tree.path)
        importer = find_tree_importer(url)
        if importer is None:
            raise BX("No valid importer found for %s" % url)
        if not importer.treeinfo.images:
            logging.info("%s has no install images, skipping", url)
            return
        options = copy.deepcopy(self.options)
        options.name = options.name or self.compose.name
        options.variant = [tree.variant]
        options.arch = [tree.arch]
        importer.process(
            [os.path.join(base, tree.path) for base in urls],
            options,
            repos=self.find_repos(tree) if importer.strategy.uses_compose_repos else [],
            tags=self.compose.tags,
            isos_path=os.path.join(tree.path_to_compose, tree.isos) if tree.isos else None,
        )
        self.distro_trees.append(importer.tree)

    def process(self, urls, options):
        exit_status = 0
        self.options = options
        self.scheduler = SchedulerProxy(self.options)
        self.distro_trees = []
        for tree in self.compose.trees:
            if options.variant and tree.variant not in options.variant:
                continue
            if options.arch and tree.arch not in options.arch:
                continue
            try:
                self.import_tree(tree, urls)
            except BX as err:
                if not options.ignore_missing:
                    exit_status = 1
                    logging.warning(err)
        if not self.distro_trees and not exit_status:
            raise BX("No installable tree found in %s" % self.compose.url)
        return exit_status


def find_compose_importer(url: str) -> ComposeInfo | None:
    """Return the importer if the URL is a compose"""
    compose = read_composeinfo(url)
    if compose is None:
        return None
    logging.info("Attempting to import: %s", url)
    return ComposeInfo(compose)
