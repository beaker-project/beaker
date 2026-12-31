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
from bkr.labcontroller.distro_import.scheduler import SchedulerProxy
from bkr.labcontroller.distro_import.treeinfo import TreeMetadata, read_treeinfo
from bkr.labcontroller.distro_import.trees.base import TreeStrategy
from bkr.labcontroller.distro_import.trees.fedora import FedoraTree
from bkr.labcontroller.distro_tree import ImportedTree


def _get_url_by_scheme(urls, scheme):
    """Return the first url that matches the given scheme"""
    for url in urls:
        method = url.split(":", 1)[0]
        if method == scheme:
            return url
    return None


class TreeInfo(Importer):
    """Import one tree from its .treeinfo"""

    tree: ImportedTree

    def __init__(self, treeinfo: TreeMetadata, strategy: TreeStrategy):
        self.treeinfo = treeinfo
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
        http_url_components = list(urllib.parse.urlparse(self.treeinfo.url))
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
                name='RHEL-10.3',
                arches=[], arch='x86_64',
                osmajor='RedHatEnterpriseLinux10', osminor='3',
                variant='BaseOS', tree_build_time='1793218703',
                urls=['nfs://example.invalid:/RHEL-10.3/BaseOS/x86_64/os/',
                      'http://example.invalid/RHEL-10.3/BaseOS/x86_64/os/'],
                repos=[
                    dict(repoid='BaseOS', type='variant', path='../../../BaseOS/x86_64/os'),
                    dict(repoid='AppStream', type='variant', path='../../../AppStream/x86_64/os'),
                ],
                images=[
                    dict(type='kernel', path='images/pxeboot/vmlinuz'),
                    dict(type='initrd', path='images/pxeboot/initrd.img'),
                ])

        """
        self.options = options
        self.scheduler = SchedulerProxy(options)
        self.tree = {}
        # Make sure all url's end with /
        urls = [os.path.join(url, "") for url in urls]
        self.tree["urls"] = urls
        family = self.options.family or self.treeinfo.family
        version = self.options.version or self.treeinfo.version
        self.tree["name"] = self.options.name or self.treeinfo.name

        try:
            self.tree["variant"] = self.options.variant[0]
        except IndexError:
            self.tree["variant"] = self.treeinfo.variant
        self.tree["arch"] = self.treeinfo.arch
        self.tree["tree_build_time"] = self.options.buildtime or self.treeinfo.build_time
        self.tree["tags"] = list(set(self.options.tags) | set(tags or []))
        self.tree["osmajor"] = "%s%s" % (family, version.split(".")[0])
        if version.find(".") != -1:
            self.tree["osminor"] = version.split(".")[1]
        else:
            self.tree["osminor"] = "0"

        self.tree["arches"] = []
        if not self.treeinfo.images:
            raise BX("%s has no install images" % self.treeinfo.url)
        if not repos:
            repos = self.strategy.find_common_repos(self.treeinfo, self.tree)
        self.tree["repos"] = self.strategy.find_repos(self.treeinfo, self.tree) + repos
        self.tree["images"] = self.treeinfo.images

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
    """Return the importer if the URL has a .treeinfo"""
    treeinfo = read_treeinfo(url)
    if treeinfo is None:
        return None
    logging.info("Attempting to import: %s", url)
    strategy = FedoraTree() if treeinfo.family.startswith("Fedora") else TreeStrategy()
    return TreeInfo(treeinfo, strategy)
