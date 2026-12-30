# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import json
import unittest
from decimal import Decimal

from bkr.server.app import app


class JsonifyTest(unittest.TestCase):
    def assert_encodes(self, obj, expected):
        self.assertEqual(json.loads(app.json.dumps(obj)), expected)

    def test_encodes_json_method_objects(self):
        class Obj:
            def __json__(self):
                return {"id": 7}

        self.assert_encodes(Obj(), {"id": 7})

    def test_encodes_sqlalchemy_object_without_json(self):
        class FakeSA:
            _sa_class_manager = object()

            def __init__(self):
                self._sa_instance_state = object()
                self.name = "foo"
                self.count = 3

        self.assert_encodes(FakeSA(), {"name": "foo", "count": 3})

    def test_encodes_dates(self):
        self.assert_encodes(datetime.date(2026, 1, 2), "2026-01-02")
        self.assert_encodes(datetime.datetime(2026, 1, 2, 3, 4, 5), "2026-01-02 03:04:05")

    def test_encodes_decimal_as_number(self):
        self.assert_encodes(Decimal("1.50"), 1.5)

    def test_encodes_sets(self):
        self.assert_encodes({1}, [1])
