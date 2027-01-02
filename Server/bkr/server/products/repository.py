# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Sequence

from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Product

_COLUMNS = {"id": Product.id, "name": Product.name}


class ProductRepository(Repository[Product]):
    model = Product

    def get_by_name(self, name: str) -> Product | None:
        """Return the product with the given name, or None."""
        return self.session.scalars(select(Product).where(Product.name == name)).one_or_none()

    def list_all(self) -> Sequence[Product]:
        """Return all products."""
        return self.session.scalars(select(Product)).all()

    def list(self, query: ListQuery) -> Page[Product]:
        """Return one page of products."""
        return paginate(
            self.session,
            select(Product),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Product.name],
        )
