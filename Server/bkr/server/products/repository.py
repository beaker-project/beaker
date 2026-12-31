# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.sql import select

from bkr.server.core.repository import Repository
from bkr.server.model import Product


class ProductRepository(Repository[Product]):
    model = Product

    def get_by_name(self, name: str) -> Product | None:
        """Return the product with the given name, or None."""
        return self.session.scalars(select(Product).where(Product.name == name)).one_or_none()
