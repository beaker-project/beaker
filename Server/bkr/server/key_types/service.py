# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING

from bkr.server.core.errors import InvalidError, NotFoundError
from bkr.server.database import AnySession
from bkr.server.key_types.repository import KeyRepository
from bkr.server.key_types.schemas import CreateKeyTypeRequest, UpdateKeyTypeRequest
from bkr.server.model import Key


def get(session: AnySession, key_name: str) -> Key:
    """Return the key type with the given name."""
    key = KeyRepository(session).get_by_name(key_name)
    if key is None:
        raise NotFoundError("Key type %s does not exist" % key_name)
    return key


def create(session: AnySession, new: CreateKeyTypeRequest) -> Key:
    """Add a key type."""
    if KeyRepository(session).get_by_name(new.key_name) is not None:
        raise InvalidError("Key type %s already exists" % new.key_name)
    key = Key(key_name=new.key_name, numeric=new.numeric)
    KeyRepository(session).add(key)
    return key


def update(session: AnySession, key_name: str, changes: UpdateKeyTypeRequest) -> Key:
    """Change a key type."""
    key = get(session, key_name)
    if changes.key_name is not MISSING:
        if KeyRepository(session).get_by_name(changes.key_name) not in (None, key):
            raise InvalidError("Key type %s already exists" % changes.key_name)
        key.rename(changes.key_name)
    if changes.numeric is not MISSING:
        key.set_numeric(changes.numeric)
    session.flush()
    return key


def delete(session: AnySession, key_name: str) -> None:
    """Delete a key type and its values on all systems."""
    KeyRepository(session).remove(get(session, key_name))
