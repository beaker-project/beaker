# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import configparser
import posixpath
from collections.abc import Iterator
from dataclasses import dataclass, field

import productmd.composeinfo

from bkr.common.bexceptions import BX
from bkr.labcontroller.distro_import.base import read_url


@dataclass(frozen=True)
class ComposeRepo:
    """One repo of a compose, with the path relative to the compose"""

    repoid: str
    type: str
    path: str


@dataclass(frozen=True)
class ComposeTree:
    """One tree of a compose, with the paths relative to the compose"""

    variant: str
    arch: str
    path: str
    isos: str | None = None
    repos: list[ComposeRepo] = field(default_factory=list)

    @property
    def path_to_compose(self) -> str:
        """Return the relative path from the tree to the compose, for example `../../..`"""
        return "/".join(".." for _ in self.path.strip("/").split("/"))


@dataclass(frozen=True)
class ComposeMetadata:
    """What composeinfo.json or .composeinfo says about a compose"""

    url: str
    name: str
    tags: list[str]
    trees: list[ComposeTree]


def _repos(
    variant: str, repo_type: str, repository: str | None, debug_repository: str | None
) -> list[ComposeRepo]:
    """Return the repo and the debug repo of the variant"""
    repos = []
    if repository:
        repos.append(ComposeRepo(variant, repo_type, repository))
    if debug_repository:
        repos.append(ComposeRepo(f"{variant}-debuginfo", "debug", debug_repository))
    return repos


def _read_json(url: str) -> ComposeMetadata | None:
    """Return the metadata from metadata/composeinfo.json"""
    path = "metadata/composeinfo.json"
    content = read_url(posixpath.join(url, path))
    if content is None:
        return None
    composeinfo = productmd.composeinfo.ComposeInfo()
    try:
        composeinfo.loads(content)
    except (KeyError, TypeError, ValueError) as e:
        raise BX(f"{posixpath.join(url, path)} is not parsable: {e}")
    variants = composeinfo.get_variants(recursive=True)

    def repos(arch: str) -> list[ComposeRepo]:
        return [
            repo
            for variant in variants
            for repo in _repos(
                str(variant.uid),
                str(variant.type),
                variant.paths.repository.get(arch),
                variant.paths.debug_repository.get(arch),
            )
        ]

    return ComposeMetadata(
        url=url,
        name=str(composeinfo.compose.id),
        tags=str(composeinfo.compose.label or "").split(),
        trees=[
            ComposeTree(
                variant=str(variant.uid),
                arch=arch,
                path=variant.paths.os_tree[arch],
                isos=variant.paths.isos.get(arch),
                repos=repos(arch),
            )
            for variant in variants
            for arch in sorted(variant.arches)
            if variant.paths.os_tree.get(arch)
        ],
    )


def _read_ini(url: str) -> ComposeMetadata | None:
    """Return the metadata from .composeinfo, the format before composeinfo.json"""
    path = ".composeinfo"
    content = read_url(posixpath.join(url, path))
    if content is None:
        return None
    parser = configparser.ConfigParser()

    def split(section: str, option: str) -> list[str]:
        return [
            value.strip()
            for value in parser.get(section, option, fallback="").split(",")
            if value.strip()
        ]

    def repos(variant: str, arch: str) -> Iterator[ComposeRepo]:
        section = f"variant-{variant}"
        for child in split(section, "variants"):
            yield from repos(child, arch)
        yield from _repos(
            variant,
            parser.get(section, "type", fallback=""),
            parser.get(f"{section}.{arch}", "repository", fallback=None),
            parser.get(f"{section}.{arch}", "debuginfo", fallback=None),
        )

    try:
        parser.read_string(content)
        if not split("product", "variants"):
            return None
        return ComposeMetadata(
            url=url,
            name=parser.get("product", "name"),
            tags=parser.get("compose", "label", fallback="").split(),
            trees=[
                ComposeTree(
                    variant=variant,
                    arch=arch,
                    path=parser.get(f"variant-{variant}.{arch}", "os_dir"),
                    isos=parser.get(f"variant-{variant}.{arch}", "isos", fallback=None),
                    repos=list(repos(variant, arch)),
                )
                for variant in split("product", "variants")
                for arch in split(f"variant-{variant}", "arches")
                if arch != "src"
            ],
        )
    except configparser.Error as e:
        raise BX(f"{posixpath.join(url, path)} is not parsable: {e}")


def read_composeinfo(url: str) -> ComposeMetadata | None:
    """Return the metadata of the compose, or None if the URL is not a compose"""
    return _read_json(url) or _read_ini(url)
