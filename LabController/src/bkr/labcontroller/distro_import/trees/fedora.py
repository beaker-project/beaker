# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

from bkr.labcontroller.distro_import.base import url_exists
from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeInfoMixin


class TreeInfoFedora(TreeInfoMixin):
    # This is basically the same as TreeInfoRHEL5 except that it hardcodes
    # 'Fedora' in the repoids.
    """ """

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
        if not parser.get("general", "family").startswith("Fedora"):
            return False
        # Arm uses a different importer because of all the kernel types.
        if parser.get("general", "arch") in ["arm", "armhfp"]:
            return False
        return parser

    def get_kernel_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "kernel")

    def get_initrd_path(self):
        return self.parser.get("images-%s" % self.tree["arch"], "initrd")

    def find_common_repos(self, repo_base, arch):
        """
        Fedora repos
        ../debug/repodata
        """
        repo_paths = [
            ("Fedora-debuginfo", "debug", "../debug"),
        ]
        repos = []
        for repo in repo_paths:
            if url_exists(os.path.join(repo_base, repo[2], "repodata")):
                repos.append(
                    dict(
                        repoid=repo[0],
                        type=repo[1],
                        path=repo[2],
                    )
                )
        return repos

    def find_repos(self):
        """
        using info from known locations

        """
        repos = []
        repo_paths = [
            ("Fedora", "variant", "."),
            ("Fedora-Everything", "fedora", "../../../Everything/%s/os" % self.tree["arch"]),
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


class TreeInfoFedoraArm(TreeInfoFedora):
    """ """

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
        if not parser.get("general", "family").startswith("Fedora"):
            return False
        # Arm uses a different importer because of all the kernel types.
        if parser.get("general", "arch") not in ["arm", "armhfp"]:
            return False
        return parser

    def get_kernel_path(self, kernel_type=None):
        if kernel_type:
            kernel_type = "%s-" % kernel_type
        else:
            kernel_type = ""
        return self.parser.get("images-%s%s" % (kernel_type, self.tree["arch"]), "kernel")

    def get_initrd_path(self, kernel_type=None):
        if kernel_type:
            kernel_type = "%s-" % kernel_type
        else:
            kernel_type = ""
        return self.parser.get("images-%s%s" % (kernel_type, self.tree["arch"]), "initrd")

    def get_uimage_path(self, kernel_type=None):
        if kernel_type:
            kernel_type = "%s-" % kernel_type
        else:
            kernel_type = ""
        return self.parser.get("images-%s%s" % (kernel_type, self.tree["arch"]), "uimage", "")

    def get_uinitrd_path(self, kernel_type=None):
        if kernel_type:
            kernel_type = "%s-" % kernel_type
        else:
            kernel_type = ""
        return self.parser.get("images-%s%s" % (kernel_type, self.tree["arch"]), "uinitrd", "")

    def get_images(self):
        images = []
        images.append(dict(type="kernel", path=self.get_kernel_path()))
        images.append(dict(type="initrd", path=self.get_initrd_path()))
        uimage = self.get_uimage_path()
        if uimage:
            images.append(dict(type="uimage", path=uimage))
        uinitrd = self.get_uinitrd_path()
        if uinitrd:
            images.append(dict(type="uinitrd", path=uinitrd))
        kernel_type_string = self.parser.get(self.tree["arch"], "platforms", "")
        kernel_types = map(
            lambda item: item.strip(), (kernel_type_string and kernel_type_string.split(",")) or []
        )
        for kernel_type in kernel_types:
            images.append(
                dict(
                    type="kernel",
                    kernel_type=kernel_type,
                    path=self.get_kernel_path(kernel_type=kernel_type),
                )
            )
            images.append(
                dict(
                    type="uimage",
                    kernel_type=kernel_type,
                    path=self.get_uimage_path(kernel_type=kernel_type),
                )
            )
            images.append(
                dict(
                    type="initrd",
                    kernel_type=kernel_type,
                    path=self.get_initrd_path(kernel_type=kernel_type),
                )
            )
            images.append(
                dict(
                    type="uinitrd",
                    kernel_type=kernel_type,
                    path=self.get_uinitrd_path(kernel_type=kernel_type),
                )
            )
        return images
