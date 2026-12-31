# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify

from bkr.server.app import app
from bkr.server.flask_util import json_collection
from bkr.server.model import Product


def _serialize_product(product):
    return {
        "id": product.id,
        "name": product.name,
    }


def list_products():
    """Return one page of products, filtered and sorted by the query string."""
    query = Product.query.order_by(Product.name)
    result = json_collection(
        query,
        columns={
            "id": Product.id,
            "name": Product.name,
        },
    )
    result["entries"] = [_serialize_product(product) for product in result["entries"]]
    return result


@app.route("/products", methods=["GET"])
def get_products():
    return jsonify(list_products())
