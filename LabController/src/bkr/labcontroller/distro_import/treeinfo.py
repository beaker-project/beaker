# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import configparser
import io
import re
from dataclasses import dataclass

import productmd.discinfo
import productmd.treeinfo

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import read_url


@dataclass(frozen=True)
class TreeMetadata:
    """What .treeinfo and .discinfo say about one tree"""

    url: str
    family: str
    name: str
    version: str
    arch: str
    variant: str
    build_time: str
    images: list[dict[str, str]]


def _read_release(url: str) -> str:
    """Return the release from .discinfo, for example `AlmaLinux 10.3`"""
    content = read_url(f"{url}/.discinfo")
    if content is None:
        return ""
    discinfo = productmd.discinfo.DiscInfo()
    try:
        discinfo.loads(content)
    except (IndexError, TypeError, ValueError):
        return ""
    return str(discinfo.description)


def _full_version(version: str, release: str) -> str:
    """Return the version, with the minor version of the release if it has none"""
    match = re.search(rf"(?<!\S){re.escape(version)}\.\d+$", release)
    return match[0] if match and "." not in version else version


def read_treeinfo(url: str) -> TreeMetadata | None:
    """Return the metadata of the tree, or None if it has no .treeinfo"""
    content = read_url(f"{url}/.treeinfo")
    if content is None:
        return None
    treeinfo = productmd.treeinfo.TreeInfo()
    try:
        parser = treeinfo.parse_file(io.StringIO(content))
        treeinfo.deserialize(parser)
    except (configparser.Error, KeyError, TypeError, ValueError) as e:
        raise BX(f"{url}/.treeinfo is not parsable: {e}")
    family = str(treeinfo.release.name)
    version = str(treeinfo.release.version)
    arch = str(treeinfo.tree.arch)
    full_version = _full_version(version, _read_release(url))
    name = parser.get("general", "name", fallback=f"{family} {version}")
    if name.endswith(f" {version}"):
        name = name.removesuffix(version) + full_version
    images = treeinfo.images.images.get(arch, {})
    return TreeMetadata(
        url=url,
        family=family.replace(" ", ""),
        name=name,
        version=full_version.replace("-", "."),
        arch=arch,
        variant=parser.get("general", "variant", fallback=""),
        build_time=str(treeinfo.tree.build_timestamp),
        images=[
            {"type": image, "path": str(images[image])}
            for image in ("kernel", "initrd")
            if image in images
        ],
    )
