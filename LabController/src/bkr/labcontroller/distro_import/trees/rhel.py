# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser
from bkr.labcontroller.distro_import.trees.arm import ARM_ARCHES, get_arm_images
from bkr.labcontroller.distro_import.trees.base import TreeStrategy, get_addon_repos
from bkr.labcontroller.distro_tree import ImportedTree


def has_general_repository(treeinfo: Tparser) -> bool:
    """Return whether .treeinfo has the images and the repository, but no variants"""
    images = f"images-{treeinfo.get('general', 'arch')}"
    return bool(
        treeinfo.get(images, "kernel", "")
        and treeinfo.get(images, "initrd", "")
        and treeinfo.has_option("general", "repository")
        and not treeinfo.has_section_startswith("variant-")
    )


class RhelTree(TreeStrategy):
    # Only used in RHEL7 prior to GA?!?
    # No variant-* sections, general has repository key, and addons key
    # pointing at addon-* sections.
    """RHEL, with the repository in `[general]`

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

    def matches(self, treeinfo: Tparser) -> bool:
        return (
            super().matches(treeinfo)
            and has_general_repository(treeinfo)
            and treeinfo.get("general", "arch") not in ARM_ARCHES
        )

    def find_repos(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        path = treeinfo.get("general", "repository")
        distro_repo = {"repoid": "distro", "type": "distro", "path": path}
        return [distro_repo, *get_addon_repos(treeinfo, "general")]


class RhelArmTree(RhelTree):
    """RHEL on ARM, with images for several kernel types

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

    def matches(self, treeinfo: Tparser) -> bool:
        return (
            TreeStrategy.matches(self, treeinfo)
            and has_general_repository(treeinfo)
            and treeinfo.get("general", "arch") in ARM_ARCHES
        )

    def get_images(self, treeinfo: Tparser, tree: ImportedTree) -> list[dict[str, str]]:
        return get_arm_images(treeinfo, tree["arch"])
