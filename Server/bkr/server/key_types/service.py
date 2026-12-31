# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING

from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.key_types import repository
from bkr.server.key_types.schemas import CreateKeyTypeRequest, UpdateKeyTypeRequest
from bkr.server.model import Key


def _get(session: AnySession, key_name: str) -> Key:
    key = repository.get_by_name(session, key_name)
    if key is None:
        raise NotFoundError("Key type %s does not exist" % key_name)
    return key


def create(session: AnySession, new: CreateKeyTypeRequest) -> None:
    """Add a key type."""
    if repository.get_by_name(session, new.key_name) is not None:
        raise InvalidError("Key type %s already exists" % new.key_name)
    repository.add(session, Key(key_name=new.key_name, numeric=new.numeric))


def update(session: AnySession, key_name: str, changes: UpdateKeyTypeRequest) -> str:
    """Change a key type and return its name, which can be a new one."""
    key = _get(session, key_name)
    if changes.key_name is not MISSING:
        if repository.get_by_name(session, changes.key_name) not in (None, key):
            raise InvalidError("Key type %s already exists" % changes.key_name)
        key.key_name = changes.key_name
    if changes.numeric is not MISSING:
        key.numeric = changes.numeric
    session.flush()
    return key.key_name


def delete(session: AnySession, key_name: str) -> None:
    """Delete a key type and its values on all systems."""
    repository.remove(session, _get(session, key_name))
