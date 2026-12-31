# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json
import logging
import os
import pprint
import urllib.parse
import xmlrpc.client

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import Importer, IncompleteTree, url_exists
from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.scheduler import SchedulerProxy
from bkr.labcontroller.distro_import.trees.base import TreeStrategy
from bkr.labcontroller.distro_import.trees.fedora import FedoraArmTree, FedoraTree
from bkr.labcontroller.distro_import.trees.legacy import LegacyTree
from bkr.labcontroller.distro_import.trees.rhel import RhelArmTree, RhelTree
from bkr.labcontroller.distro_import.trees.rhel5 import Rhel5Tree
from bkr.labcontroller.distro_import.trees.rhel6 import Rhel6Tree
from bkr.labcontroller.distro_import.trees.rhel7 import Rhel7Tree
from bkr.labcontroller.distro_import.trees.rhvh import RhvhTree
from bkr.labcontroller.distro_tree import ImportedTree


def _get_url_by_scheme(urls, scheme):
    """Return the first url that matches the given scheme"""
    for url in urls:
        method = url.split(":", 1)[0]
        if method == scheme:
            return url
    return None


STRATEGIES: list[TreeStrategy] = [
    LegacyTree(),
    Rhel5Tree(),
    FedoraTree(),
    FedoraArmTree(),
    Rhel6Tree(),
    RhvhTree(),
    Rhel7Tree(),
    RhelTree(),
    RhelArmTree(),
]


class TreeInfo(Importer):
    """Import one tree from its .treeinfo"""

    tree: ImportedTree

    def __init__(self, parser: Tparser, strategy: TreeStrategy):
        self.parser = parser
        self.strategy = strategy

    def check_input(self, options):
        self.check_variants(options.variant, single=False)
        self.check_arches(options.arch, single=False)

    def _installable_isos_url(self, nfs_url, isos_path_from_compose=None):
        """Returns the URL of an installable iso.

        The scheme of the returned URL is 'nfs+iso',
        which only has meaning to Beaker.
        """

        # Without a path we just guess, based on
        # well known locations for each family
        isos_path = isos_path_from_compose or self.strategy.isos_path
        http_url_components = list(urllib.parse.urlparse(self.parser.url))
        http_url_path = http_url_components[2]
        normalized_isos_path = os.path.normpath(os.path.join(http_url_path, isos_path))
        if not normalized_isos_path.endswith("/"):
            normalized_isos_path += "/"
        http_url_components[2] = normalized_isos_path
        http_isos_url = urllib.parse.urlunparse(http_url_components)
        reachable_iso_dir = url_exists(http_isos_url)
        if isos_path_from_compose and not reachable_iso_dir:
            # If .composeinfo says the isos path is there but it isn't, we
            # should let it be known.
            raise IncompleteTree(
                "Could not find iso url %s as specified in composeinfo" % http_isos_url
            )
        if not isos_path_from_compose and not reachable_iso_dir:
            # We can't find the isos path, but we were only ever guessing.
            return None
        if reachable_iso_dir:
            # We've found the isos path via http, convert it back to
            # nfs+iso URL.
            nfs_url_components = list(urllib.parse.urlparse(nfs_url))
            nfs_url_path = nfs_url_components[2]
            normalized_isos_path = os.path.normpath(os.path.join(nfs_url_path, isos_path))
            if not normalized_isos_path.endswith("/"):
                normalized_isos_path += "/"
            nfs_isos_url_components = list(nfs_url_components)
            nfs_isos_url_components[2] = normalized_isos_path
            nfs_isos_url_components[0] = "nfs+iso"
            return urllib.parse.urlunparse(nfs_isos_url_components)

    def process(self, urls, options, repos=None, tags=None, isos_path=None):
        """
        distro_data = dict(
                name='RHEL-6-U1',
                arches=['i386', 'x86_64'], arch='x86_64',
                osmajor='RedHatEnterpriseLinux6', osminor='1',
                variant='Workstation', tree_build_time=1305067998.6483951,
                urls=['nfs://example.invalid:/RHEL-6-Workstation/U1/x86_64/os/',
                      'file:///net/example.invalid/RHEL-6-Workstation/U1/x86_64/os/',
                      'http://example.invalid/RHEL-6-Workstation/U1/x86_64/os/'],
                repos=[
                    dict(repoid='Workstation', type='os', path=''),
                    dict(repoid='ScalableFileSystem', type='addon', path='ScalableFileSystem/'),
                    dict(repoid='optional', type='addon', path='../../optional/x86_64/os/'),
                    dict(repoid='debuginfo', type='debug', path='../debug/'),
                ],
                images=[
                    dict(type='kernel', path='images/pxeboot/vmlinuz'),
                    dict(type='initrd', path='images/pxeboot/initrd.img'),
                ])

        """
        if not repos:
            repos = []
        self.options = options
        self.scheduler = SchedulerProxy(options)
        self.tree = {}
        # Make sure all url's end with /
        urls = [os.path.join(url, "") for url in urls]
        self.tree["urls"] = urls
        family = self.options.family or self.parser.get("general", "family").replace(" ", "")
        version = self.options.version or self.parser.get("general", "version").replace("-", ".")
        self.tree["name"] = self.options.name or self.parser.get(
            "general", "name", "%s-%s" % (family, version)
        )

        try:
            self.tree["variant"] = self.options.variant[0]
        except IndexError:
            self.tree["variant"] = self.parser.get("general", "variant", "")
        self.tree["arch"] = self.strategy.get_arch(self.parser)
        self.tree["tree_build_time"] = self.options.buildtime or self.parser.get(
            "general", "timestamp", self.parser.last_modified
        )
        common_tags = tags or []  # passed in from .composeinfo
        labels = self.parser.get("general", "label", "")
        self.tree["tags"] = list(
            set(self.options.tags)
            | set(common_tags)
            | set(map(lambda label: label.strip(), (labels and labels.split(",")) or []))
        )
        self.tree["osmajor"] = "%s%s" % (family, version.split(".")[0])
        if version.find(".") != -1:
            self.tree["osminor"] = version.split(".")[1]
        else:
            self.tree["osminor"] = "0"

        arches = self.parser.get("general", "arches", "")
        self.tree["arches"] = list(
            map(lambda arch: arch.strip(), (arches and arches.split(",")) or [])
        )
        if not url_exists(self.parser.url):
            raise BX("%s no os_dir found" % self.parser.url)
        # These would have been passed from the Compose*.process()
        common_repos = repos
        if not common_repos:
            common_repos = self.strategy.find_common_repos(self.parser, self.tree)
        self.tree["repos"] = self.strategy.find_repos(self.parser, self.tree) + common_repos

        # Add install images
        self.tree["images"] = self.strategy.get_images(self.parser, self.tree)

        if not self.options.preserve_install_options:
            self.tree["kernel_options"] = self.options.kopts
            self.tree["kernel_options_post"] = self.options.kopts_post
            self.tree["ks_meta"] = self.options.ks_meta
        nfs_url = _get_url_by_scheme(urls, "nfs")
        if nfs_url:
            try:
                nfs_isos_url = self._installable_isos_url(nfs_url, isos_path)
            except IncompleteTree as e:
                logging.warning(str(e))
            else:
                if nfs_isos_url:
                    self.tree["urls"].append(nfs_isos_url)

        self.strategy.extend_tree(self.parser, self.tree)
        if options.json:
            print(json.dumps(self.tree))
        logging.debug("\n%s" % pprint.pformat(self.tree))
        try:
            self.add_to_beaker()
            logging.info(
                "%s %s %s added to beaker."
                % (self.tree["name"], self.tree["variant"], self.tree["arch"])
            )
        except (OSError, xmlrpc.client.Fault) as e:
            raise BX(
                "failed to add %s %s %s to beaker: %s"
                % (self.tree["name"], self.tree["variant"], self.tree["arch"], e)
            )

    def add_to_beaker(self):
        self.scheduler.add_distro(self.tree)

    def run_jobs(self):
        arches = [self.tree["arch"]]
        variants = [self.tree["variant"]]
        name = self.tree["name"]
        tags = self.tree.get("tags", [])
        osversion = "%s.%s" % (self.tree["osmajor"], self.tree["osminor"])
        self.scheduler.run_distro_test_job(
            name=name, tags=tags, osversion=osversion, arches=arches, variants=variants
        )


def find_tree_importer(url: str) -> TreeInfo | None:
    """Return an importer with the first strategy which matches .treeinfo"""
    treeinfo = Tparser()
    if not treeinfo.parse(url):
        return None
    for strategy in STRATEGIES:
        if strategy.matches(treeinfo):
            logging.debug("\tStrategy %s matches", type(strategy).__name__)
            logging.info("Attempting to import: %s", url)
            return TreeInfo(treeinfo, strategy)
        logging.debug("\tStrategy %s does not match", type(strategy).__name__)
    return None
