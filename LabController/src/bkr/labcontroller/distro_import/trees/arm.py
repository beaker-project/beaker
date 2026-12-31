# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.labcontroller.distro_import.parser import Tparser

ARM_ARCHES = ("arm", "armhfp")


def get_arm_images(treeinfo: Tparser, arch: str) -> list[dict[str, str]]:
    """Return the install images for all kernel types"""
    section = f"images-{arch}"
    images = [
        {"type": "kernel", "path": treeinfo.get(section, "kernel")},
        {"type": "initrd", "path": treeinfo.get(section, "initrd")},
    ]
    for image_type in ("uimage", "uinitrd"):
        path = treeinfo.get(section, image_type, "")
        if path:
            images.append({"type": image_type, "path": path})
    kernel_types = [item.strip() for item in treeinfo.get(arch, "platforms", "").split(",")]
    for kernel_type in filter(None, kernel_types):
        section = f"images-{kernel_type}-{arch}"
        paths = {
            "kernel": treeinfo.get(section, "kernel"),
            "uimage": treeinfo.get(section, "uimage", ""),
            "initrd": treeinfo.get(section, "initrd"),
            "uinitrd": treeinfo.get(section, "uinitrd", ""),
        }
        images.extend(
            {"type": image_type, "kernel_type": kernel_type, "path": path}
            for image_type, path in paths.items()
        )
    return images
