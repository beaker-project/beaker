# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import configparser
import logging

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, get_addon_repos
from bkr.labcontroller.distro_tree import ImportedTree


class Rhel6Tree(TreeStrategy):
    # Used in RHS2 and RHEL6.
    # variant-* section has a repository key, and an addons key pointing at
    # addon-* sections.
    """RHEL 6, with a `[variant-*]` section for each variant

    [addon-ScalableFileSystem]
    identity = ScalableFileSystem/ScalableFileSystem.cert
    name = Scalable Filesystem Support
    repository = ScalableFileSystem

    [addon-ResilientStorage]
    identity = ResilientStorage/ResilientStorage.cert
    name = Resilient Storage
    repository = ResilientStorage

    [images-x86_64]
    kernel = images/pxeboot/vmlinuz
    initrd = images/pxeboot/initrd.img
    boot.iso = images/boot.iso

    [general]
    family = Red Hat Enterprise Linux
    timestamp = 1328166952.001091
    variant = Server
    totaldiscs = 1
    version = 6.3
    discnum = 1
    packagedir = Packages
    variants = Server
    arch = x86_64

    [images-xen]
    initrd = images/pxeboot/initrd.img
    kernel = images/pxeboot/vmlinuz

    [variant-Server]
    addons = ResilientStorage,HighAvailability,ScalableFileSystem,LoadBalancer
    identity = Server/Server.cert
    repository = Server/repodata

    [addon-HighAvailability]
    identity = HighAvailability/HighAvailability.cert
    name = High Availability
    repository = HighAvailability

    [checksums]
    images/pxeboot/initrd.img = sha256:4ffa63cd7780ec0715bd1c50b9eda177ecf28c58094ca519cfb6bb6aca5c225a
    images/efiboot.img = sha256:d9ba2cc6fd3286ed7081ce0846e9df7093f5d524461580854b7ac42259c574b1
    images/boot.iso = sha256:5e10d6d4e6e22a62cae1475da1599a8dac91ff7c3783fda7684cf780e067604b
    images/pxeboot/vmlinuz = sha256:7180f7f46682555cb1e86a9f1fbbfcc193ee0a52501de9a9002c34528c3ef9ab
    images/install.img = sha256:85aaf9f90efa4f43475e4828168a3f7755ecc62f6643d92d23361957160dbc69
    images/efidisk.img = sha256:e9bf66f54f85527e595c4f3b5afe03cdcd0bf279b861c7a20898ce980e2ce4ff

    [stage2]
    mainimage = images/install.img

    [addon-LoadBalancer]
    identity = LoadBalancer/LoadBalancer.cert
    name = Load Balancer
    repository = LoadBalancer
    """

    def matches(self, treeinfo: Tparser) -> bool:
        if not super().matches(treeinfo):
            return False
        images = f"images-{treeinfo.get('general', 'arch')}"
        variants = [section for section in treeinfo.sections() if section.startswith("variant-")]
        return bool(
            treeinfo.get(images, "kernel", "")
            and treeinfo.get(images, "initrd", "")
            and variants
            and all(treeinfo.has_option(variant, "addons") for variant in variants)
        )

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        section = f"variant-{tree['variant']}"
        repos = []
        try:
            # remove the /repodata from the entry, this should not be there
            path = treeinfo.get(section, "repository").replace("/repodata", "")
            repos.append({"repoid": tree["variant"], "type": "variant", "path": path})
        except (configparser.NoSectionError, configparser.NoOptionError) as e:
            logging.debug(".treeinfo has no repository for variant %s, %s" % (treeinfo.url, e))
        return repos + get_addon_repos(treeinfo, section)
