# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeInfoMixin


class TreeInfoLegacy(TreeInfoMixin):
    """
    This version of .treeinfo importer has a workaround for missing
    images-$arch sections.
    """

    kernels = [
        "images/pxeboot/vmlinuz",
        "images/kernel.img",
        "ppc/ppc64/vmlinuz",
        "ppc/chrp/vmlinuz",
        # We don't support iSeries right now 'ppc/iSeries/vmlinux',
    ]
    initrds = [
        "images/pxeboot/initrd.img",
        "images/initrd.img",
        "ppc/ppc64/ramdisk.image.gz",
        "ppc/chrp/ramdisk.image.gz",
        # We don't support iSeries right now 'ppc/iSeries/ramdisk.image.gz',
    ]

    isos_path = "../ftp-isos/"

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
        if not (
            parser.get("general", "family").startswith("Red Hat Enterprise Linux")
            or parser.get("general", "family").startswith("CentOS")
        ):
            return False
        if int(parser.get("general", "version").split(".")[0]) > 4:
            return False
        return parser

    def get_kernel_path(self):
        try:
            return list(
                filter(
                    lambda x: url_exists(os.path.join(self.parser.url, x)) and x,
                    [kernel for kernel in self.kernels],
                )
            )[0]
        except IndexError as e:
            raise BX("%s no kernel found: %s" % (self.parser.url, e))

    def get_initrd_path(self):
        try:
            return list(
                filter(
                    lambda x: url_exists(os.path.join(self.parser.url, x)) and x,
                    [initrd for initrd in self.initrds],
                )
            )[0]
        except IndexError as e:
            raise BX("%s no kernel found: %s" % (self.parser.url, e))

    def find_repos(self, *args, **kw):
        """
        using info from .treeinfo and known locations

        RHEL4 repos
        ../repo-<VARIANT>-<ARCH>/repodata
        ../repo-debug-<VARIANT>-<ARCH>/repodata
        ../repo-srpm-<VARIANT>-<ARCH>/repodata
        arch = ppc64 = ppc

        RHEL3 repos
        ../repo-<VARIANT>-<ARCH>/repodata
        ../repo-debug-<VARIANT>-<ARCH>/repodata
        ../repo-srpm-<VARIANT>-<ARCH>/repodata
        arch = ppc64 = ppc
        """
        repos = []
        # ppc64 arch uses ppc for the repos
        arch = self.tree["arch"].replace("ppc64", "ppc")

        repo_paths = [
            ("%s-debuginfo" % self.tree["variant"], "debug", "../debug"),
            (
                "%s-debuginfo" % self.tree["variant"],
                "debug",
                "../repo-debug-%s-%s" % (self.tree["variant"], arch),
            ),
            (
                "%s-optional-debuginfo" % self.tree["variant"],
                "debug",
                "../optional/%s/debug" % arch,
            ),
            (
                "%s" % self.tree["variant"],
                "variant",
                "../repo-%s-%s" % (self.tree["variant"], arch),
            ),
            ("%s" % self.tree["variant"], "variant", "."),
            ("%s-optional" % self.tree["variant"], "optional", "../../optional/%s/os" % arch),
            ("VT", "addon", "VT"),
            ("Server", "addon", "Server"),
            ("Cluster", "addon", "Cluster"),
            ("ClusterStorage", "addon", "ClusterStorage"),
            ("Client", "addon", "Client"),
            ("Workstation", "addon", "Workstation"),
        ]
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
