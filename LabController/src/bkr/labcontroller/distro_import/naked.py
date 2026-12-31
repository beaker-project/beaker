# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import json
import logging
import os
import pprint
import time
import xmlrpc.client

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import Importer
from bkr.labcontroller.distro_import.scheduler import SchedulerProxy
from bkr.labcontroller.distro_tree import ImportedTree


class NakedTree(Importer):
    """Import one tree from the command line options"""

    tree: ImportedTree

    @classmethod
    def matches(cls, options) -> bool:
        """Return whether the options have everything needed without .treeinfo"""
        return bool(
            options.kernel
            and options.initrd
            and options.name
            and options.family
            and options.version
            and options.arch
        )

    def check_input(self, options):
        self.check_variants(options.variant, multiple=False)
        self.check_arches(options.arch, multiple=False)

    def process(self, urls, options, repos=None):
        self.scheduler = SchedulerProxy(options)
        self.tree = {}

        urls = [os.path.join(url, "") for url in urls]
        self.tree["urls"] = urls
        if not options.preserve_install_options:
            self.tree["kernel_options"] = options.kopts
            self.tree["kernel_options_post"] = options.kopts_post
            self.tree["ks_meta"] = options.ks_meta
        family = options.family
        version = options.version
        self.tree["name"] = options.name
        try:
            self.tree["variant"] = options.variant[0]
        except IndexError:
            self.tree["variant"] = ""
        try:
            self.tree["arch"] = options.arch[0]
        except IndexError:
            self.tree["arch"] = ""
        self.tree["tree_build_time"] = options.buildtime or time.time()
        self.tree["tags"] = options.tags
        self.tree["osmajor"] = "%s%s" % (family, version.split(".")[0])
        if version.find(".") != -1:
            self.tree["osminor"] = version.split(".")[1]
        else:
            self.tree["osminor"] = "0"

        self.tree["arches"] = options.arch
        self.tree["repos"] = repos or []

        # Add install images
        self.tree["images"] = []
        self.tree["images"].append(dict(type="kernel", path=options.kernel))
        self.tree["images"].append(dict(type="initrd", path=options.initrd))

        if options.json:
            print(json.dumps(self.tree))
        logging.debug("\n%s" % pprint.pformat(self.tree))
        try:
            self.add_to_beaker()
            logging.info("%s added to beaker." % self.tree["name"])
        except (OSError, xmlrpc.client.Fault) as e:
            raise BX("failed to add %s to beaker: %s" % (self.tree["name"], e))

    def add_to_beaker(self):
        self.scheduler.add_distro(self.tree)
