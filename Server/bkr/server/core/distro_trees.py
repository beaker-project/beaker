# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.schemas import DistroNameResponse, DistroTreeNameResponse
from bkr.server.model import Distro, DistroTree


def to_distro_name_response(distro: Distro) -> DistroNameResponse:
    return DistroNameResponse(id=distro.id, name=distro.name)


def to_distro_tree_name_response(distro_tree: DistroTree) -> DistroTreeNameResponse:
    return DistroTreeNameResponse(
        id=distro_tree.id,
        distro=to_distro_name_response(distro_tree.distro),
        variant=distro_tree.variant,
        arch=distro_tree.arch.arch,
    )
