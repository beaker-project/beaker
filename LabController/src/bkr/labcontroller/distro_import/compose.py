# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import configparser
import copy
import logging
import os

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import Importer, url_exists
from bkr.labcontroller.distro_import.parser import Cparser
from bkr.labcontroller.distro_import.scheduler import SchedulerProxy
from bkr.labcontroller.distro_import.trees.importer import TreeInfo, find_tree_importer
from bkr.labcontroller.distro_tree import ImportedTree


class ComposeInfo(Importer):
    """Import all trees listed in .composeinfo

    [compose]
    label = Alpha-1.2

    [product]
    family = Red Hat Enterprise Linux
    name = RHEL-8.0-20180531.2
    variants = BaseOS
    version = 8.0

    [variant-BaseOS]
    arches = x86_64
    id = BaseOS
    name = BaseOS
    type = variant
    uid = BaseOS
    variants = AppStream

    [variant-BaseOS.x86_64]
    debuginfo = BaseOS/x86_64/debug/tree
    isos = BaseOS/x86_64/iso
    os_dir = BaseOS/x86_64/os
    repository = BaseOS/x86_64/os

    [variant-AppStream]
    arches = x86_64
    id = AppStream
    name = AppStream
    type = variant
    uid = AppStream

    [variant-AppStream.x86_64]
    debuginfo = AppStream/x86_64/debug/tree
    isos = AppStream/x86_64/iso
    os_dir = AppStream/x86_64/os
    repository = AppStream/x86_64/os
    """

    distro_trees: list[ImportedTree]
    scheduler: SchedulerProxy

    def __init__(self, parser: Cparser):
        self.parser = parser

    @classmethod
    def matches(cls, composeinfo: Cparser) -> bool:
        return bool(composeinfo.get("product", "variants", ""))

    def get_tree_importer(self, url: str) -> TreeInfo:
        """Return the importer for one tree of the compose"""
        importer = find_tree_importer(url)
        if importer is None:
            raise BX("No valid importer found for %s" % url)
        return importer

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

    def get_arches(self, variant):
        """Return a list of arches for variant"""

        all_arches = self.parser.get("variant-%s" % variant, "arches").split(",")
        # Fedora 25+ .composeinfo includes src but it's not a real arch that can be installed
        if "src" in all_arches:
            all_arches.remove("src")
        specific_arches = set(self.options.arch)
        if specific_arches:
            applicable_arches = specific_arches.intersection(set(all_arches))
            return list(applicable_arches)
        return all_arches

    def get_variants(self):
        """Return a list of variants"""
        specific_variants = self.options.variant
        if specific_variants:
            return specific_variants
        return self.parser.get("product", "variants").split(",")

    def find_repos(self, repo_base, rpath, variant, arch):
        """Find all variant repos"""
        repos = []
        variants = self.parser.get("variant-%s" % variant, "variants", "")
        if variants:
            for sub_variant in variants.split(","):
                repos.extend(self.find_repos(repo_base, rpath, sub_variant, arch))

        repotype = self.parser.get("variant-%s" % variant, "type", "")
        repopath = self.parser.get("variant-%s.%s" % (variant, arch), "repository", "")
        if repopath:
            if url_exists(os.path.join(repo_base, rpath, repopath, "repodata")):
                repos.append(
                    dict(repoid=variant, type=repotype, path=os.path.join(rpath, repopath))
                )
            else:
                logging.warning("%s repo found in .composeinfo but does not exist", variant)

        debugrepopath = self.parser.get("variant-%s.%s" % (variant, arch), "debuginfo", "")
        if debugrepopath:
            if url_exists(os.path.join(repo_base, rpath, debugrepopath, "repodata")):
                repos.append(
                    dict(
                        repoid="%s-debuginfo" % variant,
                        type="debug",
                        path=os.path.join(rpath, debugrepopath),
                    )
                )
            else:
                logging.warning(
                    "%s-debuginfo repo found in .composeinfo but does not exist", variant
                )
        return repos

    def process(self, urls, options):
        exit_status = 0

        self.options = options
        self.scheduler = SchedulerProxy(self.options)
        self.distro_trees = []
        for variant in self.get_variants():
            for arch in self.get_arches(variant):
                os_dir = self.parser.get("variant-%s.%s" % (variant, arch), "os_dir")
                options = copy.deepcopy(self.options)
                if not options.name:
                    options.name = self.parser.get("product", "name")

                # our current path relative to the os_dir "../.."
                rpath = os.path.join(*[".." for i in range(len(os_dir.split("/")))])

                # find our repos, but relative from os_dir
                repos = self.find_repos(os.path.join(self.parser.url, os_dir), rpath, variant, arch)

                urls_variant_arch = [os.path.join(url, os_dir) for url in urls]
                try:
                    options.variant = [variant]
                    options.arch = [arch]
                    build = self.get_tree_importer(os.path.join(self.parser.url, os_dir))
                    labels = self.parser.get("compose", "label", "")
                    tags = [label.strip() for label in ((labels and labels.split()) or [])]
                    try:
                        isos_path = self.parser.get("variant-%s.%s" % (variant, arch), "isos")
                        isos_path = os.path.join(rpath, isos_path)
                    except configparser.NoOptionError:
                        isos_path = None
                    build.process(
                        urls_variant_arch, options, repos=repos, tags=tags, isos_path=isos_path
                    )
                    self.distro_trees.append(build.tree)
                except BX as err:
                    if not options.ignore_missing:
                        exit_status = 1
                        logging.warning(err)
        return exit_status


def find_compose_importer(url: str) -> ComposeInfo | None:
    """Return the importer if the URL has a .composeinfo with variants"""
    composeinfo = Cparser()
    if composeinfo.parse(url) and ComposeInfo.matches(composeinfo):
        logging.info("Attempting to import: %s", url)
        return ComposeInfo(composeinfo)
    return None
