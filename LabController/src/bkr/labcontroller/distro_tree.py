# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from typing import TypedDict


class DistroTree(TypedDict):
    """Distro tree as the server returns it"""

    distro_tree_id: int
    distro_name: str
    distro_osmajor: str
    distro_osversion: str
    variant: str
    arch: str
    kernel_options: str
    available: list[list[str]]
    images: list[list[str]]


class ImportedTree(TypedDict, total=False):
    """Distro tree as the importer sends it to the server"""

    name: str
    urls: list[str]
    variant: str
    arch: str
    arches: list[str]
    osmajor: str
    osminor: str
    tree_build_time: float | str
    tags: list[str]
    repos: list[dict[str, str]]
    images: list[dict[str, str]]
    kernel_options: str | None
    kernel_options_post: str | None
    ks_meta: str | None
