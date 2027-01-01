# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, get_server_base
from bkr.server.model import session
from bkr.server.tests import data_setup


class ProductsHTTPTest(DatabaseTestCase):
    def setUp(self):
        prefix = data_setup.unique_name("product%s-")
        self.query = "name:%s*" % prefix
        with session.begin():
            self.second = data_setup.create_product(product_name=prefix + "b")
            self.first = data_setup.create_product(product_name=prefix + "a")

    def get_products(self, **params):
        response = requests.get(
            get_server_base() + "products",
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def test_lists_products_by_name_without_a_login(self):
        result = self.get_products(q=self.query)
        self.assertEqual(
            [
                {"id": self.first.id, "name": self.first.name},
                {"id": self.second.id, "name": self.second.name},
            ],
            result["entries"],
        )

    def test_sorts_products(self):
        result = self.get_products(q=self.query, sort_by="name", order="desc")
        self.assertEqual(
            [self.second.name, self.first.name],
            [entry["name"] for entry in result["entries"]],
        )

    def test_products_are_paged(self):
        result = self.get_products(q=self.query, page=2, page_size=1)
        self.assertEqual(2, result["count"])
        self.assertEqual(2, result["page"])
        self.assertEqual([self.second.name], [entry["name"] for entry in result["entries"]])

    def test_rejects_unknown_sort_field(self):
        response = requests.get(get_server_base() + "products", params={"sort_by": "color"})
        self.assertEqual(400, response.status_code)
