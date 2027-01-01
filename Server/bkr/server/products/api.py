# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from spectree import Response

from bkr.server.app import app
from bkr.server.core.validation import api
from bkr.server.database import session
from bkr.server.products.repository import ProductRepository
from bkr.server.products.schemas import ProductListQuery, ProductListResponse, ProductResponse


@app.route("/products", methods=["GET"])
@api.validate(resp=Response(HTTP_200=ProductListResponse))
def get_products(query: ProductListQuery) -> ProductListResponse:
    page = ProductRepository(session).list(query)
    entries = [ProductResponse(id=product.id, name=product.name) for product in page.entries]
    return ProductListResponse.from_page(entries, page, query)
