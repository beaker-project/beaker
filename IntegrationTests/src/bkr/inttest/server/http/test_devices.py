# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session


class DevicesHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.driver = data_setup.unique_name("driver%s")
            self.network = data_setup.create_device(
                device_class="NETWORK",
                driver=self.driver,
                description="Network card",
                bus="pci",
                vendor_id="8086",
                device_id="1234",
                subsys_vendor_id="8087",
                subsys_device_id="1235",
                fw_version="1.0",
            )
            self.video = data_setup.create_device(
                device_class="VIDEO",
                driver=self.driver,
                description="A video card",
                bus="usb",
                vendor_id="10de",
                device_id="5678",
                subsys_vendor_id="10df",
                subsys_device_id="5679",
            )

    def get(self, q="", **params):
        params["q"] = ("driver:%s %s" % (self.driver, q)).strip()
        response = requests.get(
            get_server_base() + "hardware-devices",
            params=params,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def get_ids(self, q="", **params):
        return [entry["id"] for entry in self.get(q, **params)["entries"]]

    def test_describes_devices(self):
        video, network = self.get()["entries"]
        self.assertEqual(
            {
                "id": self.network.id,
                "description": "Network card",
                "class": "NETWORK",
                "bus": "pci",
                "driver": self.driver,
                "vendor_id": "8086",
                "device_id": "1234",
                "subsys_vendor_id": "8087",
                "subsys_device_id": "1235",
                "fw_version": "1.0",
            },
            network,
        )
        self.assertEqual(self.video.id, video["id"])
        self.assertIsNone(video["fw_version"])

    def test_filters_by_every_field(self):
        for q in (
            "id:%s" % self.network.id,
            "description:Network*",
            "class:NETWORK",
            "bus:pci",
            "vendor_id:8086",
            "device_id:1234",
            "subsys_vendor_id:8087",
            "subsys_device_id:1235",
            "fw_version:1.0",
            "NETWORK",
        ):
            self.assertEqual([self.network.id], self.get_ids(q), q)

    def test_sorts_by_every_field(self):
        ids = [self.network.id, self.video.id]
        for name in ("class", "bus", "device_id"):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order="desc"))
        self.assertEqual(ids[::-1], self.get_ids(sort_by="description"))

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result["count"])
        self.assertEqual([self.network.id], [entry["id"] for entry in result["entries"]])
