# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.parser import TparserRhel5
from bkr.labcontroller.distro_import.trees.base import TreeInfoMixin


class TreeInfoRhel5(TreeInfoMixin):
    # Used in RHEL5 and all CentOS releases from 5 onwards.
    # Has image locations but no repo info so we guess that.
    """
    [general]
    family = Red Hat Enterprise Linux Server
    timestamp = 1209596791.91
    totaldiscs = 1
    version = 5.2
    discnum = 1
    label = RELEASED
    packagedir = Server
    arch = ppc

    [images-ppc64]
    kernel = ppc/ppc64/vmlinuz
    initrd = ppc/ppc64/ramdisk.image.gz
    zimage = images/netboot/ppc64.img

    [stage2]
    instimage = images/minstg2.img
    mainimage = images/stage2.img

    """

    @classmethod
    def is_importer_for(cls, url, options=None):
        parser = TparserRhel5()
        if not parser.parse(url):
            return False
        for r in cls.required:
            if parser.get(r["section"], r["key"], "") == "":
                return False
        for e in cls.excluded:
            if parser.get(e["section"], e["key"], "") != "":
                return False
        if (
            not parser.has_section_startswith("images-")
            or parser.has_option("general", "repository")
            or parser.has_section_startswith("variant-")
            or parser.has_section_startswith("addon-")
        ):
            return False
        # Fedora has a special case below, see TreeInfoFedora
        if "Fedora" in parser.get("general", "family"):
            return False
        return parser

    def get_kernel_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "kernel")

    def get_initrd_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "initrd")

    def find_repos(self):
        """
        using info from known locations

        RHEL5 repos
        ../debug/repodata
        ./Server
        ./Cluster
        ./ClusterStorage
        ./VT
        ./Client
        ./Workstation

        CentOS repos
        .
        """
        # ppc64 arch uses ppc for the repos
        arch = self.tree["arch"].replace("ppc64", "ppc")

        repo_paths = [
            ("VT", "addon", "VT"),
            ("Server", "addon", "Server"),
            ("Cluster", "addon", "Cluster"),
            ("ClusterStorage", "addon", "ClusterStorage"),
            ("Client", "addon", "Client"),
            ("Workstation", "addon", "Workstation"),
            ("distro", "distro", "."),
        ]
        repos = []
        for repo in repo_paths:
            if url_exists(os.path.join(self.parser.url, repo[2], "repodata")):
                repos.append(
                    dict(
                        repoid=repo[0],
                        type=repo[1],
                        path=repo[2],
                    )
                )
        return repos
