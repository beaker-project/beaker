# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import configparser
import logging

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeInfoMixin


class TreeInfoRhel(TreeInfoMixin):
    # Only used in RHEL7 prior to GA?!?
    # No variant-* sections, general has repository key, and addons key
    # pointing at addon-* sections.
    """
    [addon-HighAvailability]
    id = HighAvailability
    name = High Availability
    repository = addons/HighAvailability
    uid = Server-HighAvailability

    [addon-LoadBalancer]
    id = LoadBalancer
    name = Load Balancer
    repository = addons/LoadBalancer
    uid = Server-LoadBalancer

    [addon-ResilientStorage]
    id = ResilientStorage
    name = Resilient Storage
    repository = addons/ResilientStorage
    uid = Server-ResilientStorage

    [addon-ScalableFileSystem]
    id = ScalableFileSystem
    name = Scalable Filesystem Support
    repository = addons/ScalableFileSystem
    uid = Server-ScalableFileSystem

    [general]
    addons = HighAvailability,LoadBalancer,ResilientStorage,ScalableFileSystem
    arch = x86_64
    family = Red Hat Enterprise Linux
    version = 7.0
    variant = Server
    timestamp =
    name = RHEL-7.0-20120201.0
    repository =

    [images-x86_64]
    boot.iso = images/boot.iso
    initrd = images/pxeboot/initrd.img
    kernel = images/pxeboot/vmlinuz

    [images-xen]
    initrd = images/pxeboot/initrd.img
    kernel = images/pxeboot/vmlinuz

    """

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
        if parser.get("images-%s" % parser.get("general", "arch"), "kernel", "") == "":
            return False
        if parser.get("images-%s" % parser.get("general", "arch"), "initrd", "") == "":
            return False
        if not parser.has_option("general", "repository") or parser.has_section_startswith(
            "variant-"
        ):
            return False
        # Arm uses a different importer because of all the kernel types.
        if parser.get("general", "arch") in ["arm", "armhfp"]:
            return False
        return parser

    def find_repos(self):
        """
        using info from .treeinfo find addon repos
        """
        repos = []
        repos.append(
            dict(repoid="distro", type="distro", path=self.parser.get("general", "repository"))
        )
        try:
            addons = self.parser.get("general", "addons")
            addons = (addons and addons.split(",")) or []
            for addon in addons:
                repopath = self.parser.get("addon-%s" % addon, "repository", "")
                if repopath:
                    repos.append(
                        dict(
                            repoid=addon,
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


class TreeInfoRhelArm(TreeInfoRhel):
    """
    [addon-HighAvailability]
    id = HighAvailability
    name = High Availability
    repository = addons/HighAvailability
    uid = Server-HighAvailability

    [addon-LoadBalancer]
    id = LoadBalancer
    name = Load Balancer
    repository = addons/LoadBalancer
    uid = Server-LoadBalancer

    [addon-ResilientStorage]
    id = ResilientStorage
    name = Resilient Storage
    repository = addons/ResilientStorage
    uid = Server-ResilientStorage

    [addon-ScalableFileSystem]
    id = ScalableFileSystem
    name = Scalable Filesystem Support
    repository = addons/ScalableFileSystem
    uid = Server-ScalableFileSystem

    [general]
    addons = HighAvailability,LoadBalancer,ResilientStorage,ScalableFileSystem
    arch = x86_64
    family = Red Hat Enterprise Linux
    version = 7.0
    variant = Server
    timestamp =
    name = RHEL-7.0-20120201.0
    repository =

    [images-x86_64]
    boot.iso = images/boot.iso
    initrd = images/pxeboot/initrd.img
    kernel = images/pxeboot/vmlinuz

    [images-xen]
    initrd = images/pxeboot/initrd.img
    kernel = images/pxeboot/vmlinuz

    """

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
        if parser.get("images-%s" % parser.get("general", "arch"), "kernel", "") == "":
            return False
        if parser.get("images-%s" % parser.get("general", "arch"), "initrd", "") == "":
            return False
        if not parser.has_option("general", "repository") or parser.has_section_startswith(
            "variant-"
        ):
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
