# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import configparser
import logging

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeInfoMixin


class TreeInfoRhel7(TreeInfoMixin):
    # Used in RHEL7 GA.
    # Main variant-* section has a repository and a variants key pointing at
    # addons (represented as additional variants).

    @classmethod
    def is_importer_for(cls, url, options=None):
        parser = Tparser()
        if not parser.parse(url):
            return False
        for r in cls.required:
            if parser.get(r["section"], r["key"], "") == "":
                return False
        for e in cls.excluded:
            if parser.get(e["section"], e["key"], "") != "":
                return False
        if parser.has_option("general", "addons") or not parser.has_section_startswith("variant-"):
            return False
        return parser

    def find_repos(self):
        repos = []
        try:
            addons = self.parser.get("variant-%s" % self.tree["variant"], "variants")
            addons = addons.split(",")
            for addon in addons:
                addon_section = "variant-%s" % addon
                addon_type = self.parser.get(addon_section, "type", "")
                # The type should be self-evident, but let's double check
                if addon_type == "addon":
                    repopath = self.parser.get(addon_section, "repository", "")
                    if repopath:
                        repos.append(
                            dict(
                                repoid=self.parser.get(addon_section, "id"),
                                type="addon",
                                path=repopath,
                            )
                        )
        except (configparser.NoSectionError, configparser.NoOptionError) as e:
            logging.debug("no addon repos for %s, %s" % (self.parser.url, e))
        return repos

    def get_kernel_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "kernel")

    def get_initrd_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "initrd")
