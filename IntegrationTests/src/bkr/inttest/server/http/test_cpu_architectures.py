# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, get_server_base
from bkr.server.model import Arch, session


class CPUArchitecturesHTTPTest(DatabaseTestCase):
    def get_cpu_architectures(self, **params):
        response = requests.get(
            get_server_base() + "cpu-architectures",
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def test_lists_cpu_architectures_by_name_without_a_login(self):
        arches = [entry["arch"] for entry in self.get_cpu_architectures()["entries"]]
        self.assertIn("x86_64", arches)
        self.assertIn("i386", arches)
        self.assertEqual(sorted(arches), arches)

    def test_filters_cpu_architectures_by_query(self):
        with session.begin():
            expected_id = Arch.by_name("x86_64").id
        result = self.get_cpu_architectures(q="arch:x86_64")
        self.assertEqual([{"id": expected_id, "arch": "x86_64"}], result["entries"])

    def test_cpu_architectures_are_paged(self):
        result = self.get_cpu_architectures(page=2, page_size=1)
        self.assertEqual(2, result["page"])
        self.assertEqual(1, len(result["entries"]))

    def test_rejects_unknown_sort_field(self):
        response = requests.get(
            get_server_base() + "cpu-architectures", params={"sort_by": "color"}
        )
        self.assertEqual(400, response.status_code)
