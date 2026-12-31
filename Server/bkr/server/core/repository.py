# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import final

from bkr.server.database import AnySession
from bkr.server.model.base import AggregateRoot


class Repository[Root: AggregateRoot]:
    """Loads and saves one aggregate root."""

    model: type[Root]

    def __init__(self, session: AnySession) -> None:
        self.session = session

    @final
    def get(self, id: int) -> Root | None:
        """Return the object with the given id, or None."""
        return self.session.get(self.model, id)

    @final
    def add(self, root: Root) -> None:
        """Save a new object with everything inside it."""
        self.session.add(root)
        self.session.flush()

    @final
    def remove(self, root: Root) -> None:
        """Delete the object with everything inside it."""
        self.session.delete(root)
        self.session.flush()
