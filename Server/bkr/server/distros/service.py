# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.errors import NotFoundError
from bkr.server.database import AnySession
from bkr.server.distro_tags.repository import DistroTagRepository
from bkr.server.distros.repository import DistroRepository
from bkr.server.distros.schemas import AddDistroTagRequest
from bkr.server.model import Distro, User


def can_tag(user: User | None) -> bool:
    """Return True if the user may add and remove distro tags."""
    return user is not None and user.has_permission("tag_distro")


def _get_for_update(session: AnySession, id: int) -> Distro:
    distro = DistroRepository(session).get_for_update(id)
    if distro is None:
        raise NotFoundError("No such distro %s" % id)
    return distro


def add_tag(session: AnySession, id: int, new: AddDistroTagRequest, user: User) -> None:
    """Add a tag to the distro."""
    _get_for_update(session, id).add_tag(
        DistroTagRepository(session).get_or_create(new.tag), user, "HTTP"
    )
    session.flush()


def remove_tag(session: AnySession, id: int, tag: str, user: User) -> None:
    """Remove a tag from the distro."""
    _get_for_update(session, id).remove_tag(tag, user, "HTTP")
    session.flush()
