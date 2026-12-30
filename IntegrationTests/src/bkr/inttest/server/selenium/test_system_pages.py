# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or

import urllib.parse

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.server.database import session


class SystemPagesTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def get_query(self, params):
        b = self.browser
        b.get(get_server_base() + "?" + urllib.parse.urlencode(params))
        self.assertEqual("Systems", b.title)
        return urllib.parse.parse_qs(urllib.parse.urlsplit(b.current_url).query)["q"][0]

    def get_translated_search(self, *searches):
        params = {}
        for i, search in enumerate(searches):
            if search[0] == "Key/Value":
                params["systemsearch-%d.keyvalue" % i] = search[1]
                search = search[:1] + search[2:]
            for name, value in zip(("table", "operation", "value"), search):
                params["systemsearch-%d.%s" % (i, name)] = value
        return self.get_query(params)

    def test_old_search_links_are_translated(self):
        for search, expected in [
            (("System/Name", "contains", "foo"), "fqdn:*foo*"),
            (("System/Name", "is", "foo.example.com"), "fqdn:foo.example.com"),
            (("System/LoanedTo", "is not", "bob"), "-loaned_to:bob"),
            (("System/Location", "contains", "rack 1"), 'location:"*rack 1*"'),
            (("System/Location", "is", 'Bob\'s "desk"'), 'location:"Bob*s *desk*"'),
            (("System/Hypervisor", "is"), "-hypervisor:*"),
            (("System/NumaNodes", "is not", ""), "numa_nodes:*"),
            (("System/Memory", "less than", "1024"), "memory:[* TO 1024}"),
            (("System/Added", "is", "2020-03-01"), "added_at:2020-03-01"),
            (("System/Added", "before", "2020-03-01"), "added_at:[* TO 2020-02-29]"),
            (("System/Added", "after", "2020-02-29"), "added_at:[2020-03-01 TO *]"),
            (("CPU/Hyper", "is", "1"), "cpu.hyper:true"),
            (("CPU/Flags", "is", "vmx"), "cpu.flags:vmx"),
            (("Devices/Driver", "is", "e1000"), "devices.driver:e1000"),
            (("Disk/Size", "greater than", "5"), "disks.size:{5 TO *]"),
            (("Key/Value", "MEMORY", "greater than", "5"), "key.MEMORY:{5 TO *]"),
        ]:
            self.assertEqual(expected, self.get_translated_search(search))

    def test_old_search_link_with_several_searches(self):
        self.assertEqual(
            "vendor:HP -arches:i386",
            self.get_translated_search(
                ("System/Vendor", "is", "HP"), ("System/Arch", "is not", "i386")
            ),
        )

    def test_every_old_search_field_is_translated(self):
        for table in [
            "CPU/Cores",
            "CPU/Family",
            "CPU/Flags",
            "CPU/Hyper",
            "CPU/Model",
            "CPU/ModelName",
            "CPU/Processors",
            "CPU/Sockets",
            "CPU/Speed",
            "CPU/Stepping",
            "CPU/Vendor",
            "Devices/Description",
            "Devices/Device_id",
            "Devices/Driver",
            "Devices/Subsys_device_id",
            "Devices/Subsys_vendor_id",
            "Devices/Vendor_id",
            "Disk/Model",
            "Disk/PhysicalSectorSize",
            "Disk/SectorSize",
            "Disk/Size",
            "System/Added",
            "System/Arch",
            "System/Group",
            "System/Hypervisor",
            "System/LabController",
            "System/LastInventoried",
            "System/Lender",
            "System/LoanComment",
            "System/LoanedTo",
            "System/Location",
            "System/Memory",
            "System/Model",
            "System/Name",
            "System/Notes",
            "System/NumaNodes",
            "System/Owner",
            "System/Pools",
            "System/PowerType",
            "System/Reserved",
            "System/SerialNumber",
            "System/Status",
            "System/Type",
            "System/User",
            "System/Vendor",
        ]:
            self.assertIn(":*", self.get_translated_search((table, "is not", "")))

    def test_other_old_links_are_translated(self):
        self.assertEqual("fqdn:*foo*", self.get_query({"simplesearch": "foo"}))
        self.assertEqual("fqdn:*", self.get_query({"simplesearch": ""}))
        self.assertEqual("type:Laptop", self.get_query({"type": "Laptop"}))

    def test_login_is_required(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        b = self.browser
        for path, title in [
            ("available", "Available Systems"),
            ("free/", "Free Systems"),
            ("mine", "My Systems"),
        ]:
            b.get(get_server_base() + path)
            b.find_element(By.NAME, "user_name").send_keys(user.user_name)
            b.find_element(By.NAME, "password").send_keys("password")
            b.find_element(By.NAME, "login").click()
            b.find_element(By.XPATH, '//title[text()="%s"]' % title)
            self.assertEqual(get_server_base() + path, b.current_url)
            b.delete_all_cookies()

    def test_shows_message_after_redirect_from_an_old_page(self):
        b = self.browser
        b.get(get_server_base() + "view/nonexistent.example.invalid")
        self.assertIn(
            "Unable to find nonexistent.example.invalid",
            b.find_element(By.CLASS_NAME, "flash").text,
        )
        self.assertEqual("Systems", b.title)
        b.get(get_server_base())
        b.find_element(By.XPATH, '//body[not(.//*[contains(@class, "flash")])]')

    def test_system_page_by_id(self):
        with session.begin():
            system = data_setup.create_system()
        b = self.browser
        for path in (
            "view?id=%s" % system.id,
            "view/?id=%s" % system.id,
            "view?fqdn=%s" % system.fqdn,
            "view/%s" % system.fqdn,
        ):
            b.get(get_server_base() + path)
            b.find_element(By.XPATH, '//h1[text()="%s"]' % system.fqdn)

    def test_system_page_with_invalid_id(self):
        b = self.browser
        for path, message in [
            ("view?id=0", "Unable to find system with id of 0"),
            ("view", "No given system to view"),
        ]:
            b.get(get_server_base() + path)
            self.assertIn(message, b.find_element(By.CLASS_NAME, "flash").text)
            self.assertEqual("Systems", b.title)
