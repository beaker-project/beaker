# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or

import datetime

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.assertions import assert_sorted
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    check_systems_grid,
    login,
    search_systems_grid,
)
from bkr.server.database import session
from bkr.server.model import (
    Hypervisor,
    Key,
    Key_Value_Int,
    Key_Value_String,
    SystemStatus,
)


class SystemSearchTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.system = data_setup.create_system(loaned=self.user)
            self.another_system = data_setup.create_system(loaned=self.user)
        self.browser = self.get_browser()

    def open_query_builder(self, path=""):
        b = self.browser
        b.get(get_server_base() + path)
        b.find_element(By.CSS_SELECTOR, ".trigger-query-builder").click()
        return b.find_element(By.CSS_SELECTOR, ".query-builder")

    def fill_row(self, modal, index, field, operator, value):
        row = modal.find_elements(By.CSS_SELECTOR, ".query-builder-row")[index]
        Select(row.find_element(By.NAME, "field")).select_by_visible_text(field)
        Select(row.find_element(By.NAME, "operator")).select_by_visible_text(operator)
        if value:
            row.find_element(By.NAME, "value").send_keys(value)

    def test_builds_query_by_status(self):
        with session.begin():
            self.system.status = SystemStatus.manual
            self.another_system.status = SystemStatus.broken
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        modal = self.open_query_builder("mine")
        self.fill_row(modal, 0, "Status", "=", "Manual")
        modal.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
        check_systems_grid(b, present=[self.system], absent=[self.another_system])

    def test_builds_query_by_multiple_key_values(self):
        with session.begin():
            self.system.key_values_string.append(
                Key_Value_String(data_setup.get_key_type("CPUMODEL"), "foocodename")
            )
            self.system.key_values_int.append(
                Key_Value_Int(data_setup.get_key_type("DISKSPACE"), 1024)
            )
        modal = self.open_query_builder()
        self.fill_row(modal, 0, "Key CPUMODEL", "=", "foocodename")
        modal.find_element(By.CLASS_NAME, "add").click()
        self.fill_row(modal, 1, "Key DISKSPACE", ">", "1000")
        modal.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
        check_systems_grid(self.browser, present=[self.system], absent=[self.another_system])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1120705
    def test_query_builder_fields_are_sorted(self):
        modal = self.open_query_builder()
        options = modal.find_element(By.NAME, "field").find_elements(By.TAG_NAME, "option")
        self.assertEqual("Name", options[0].text)
        assert_sorted([option.text for option in options[1:]], key=lambda x: x.lower())

    # https://bugzilla.redhat.com/show_bug.cgi?id=1182545
    def test_date_picker(self):
        modal = self.open_query_builder()
        self.fill_row(modal, 0, "Added", "<", "")
        modal.find_element(By.NAME, "value").click()
        self.browser.find_element(By.CSS_SELECTOR, ".datepicker td.day").click()
        value = modal.find_element(By.NAME, "value").get_attribute("value")
        datetime.datetime.strptime(value, "%Y-%m-%d")
        self.assertEqual(
            "added_at:[* TO %s}" % value, modal.find_element(By.CLASS_NAME, "query").text
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1215024
    def test_closing_script_tag_in_key_name_is_escaped(self):
        with session.begin():
            Key.lazy_create(key_name="</script>")
        modal = self.open_query_builder()
        Select(modal.find_element(By.NAME, "field")).select_by_visible_text("Key </script>")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1295998
    def test_closing_script_tag_in_search_is_escaped(self):
        bad_string = "</script><script>alert(1)</script>"
        with session.begin():
            self.system.location = bad_string
        b = self.browser
        b.get(get_server_base())
        search_systems_grid(b, 'location:"%s"' % bad_string)
        check_systems_grid(b, present=[self.system], absent=[self.another_system])
        b.refresh()
        check_systems_grid(b, present=[self.system], absent=[self.another_system])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1498804
    def test_old_search_link(self):
        with session.begin():
            self.system.hypervisor = None
            self.another_system.hypervisor = Hypervisor.by_name("KVM")
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        b.get(
            get_server_base() + "mine"
            "?systemsearch-0.table=System%2FHypervisor"
            "&systemsearch-0.operation=is"
            "&systemsearch-0.value=KVM"
        )
        self.assertEqual(
            "hypervisor:KVM",
            b.find_element(By.CSS_SELECTOR, ".grid-filter input[type=search]").get_attribute(
                "value"
            ),
        )
        check_systems_grid(b, present=[self.another_system], absent=[self.system])
        b.get(
            get_server_base() + "mine"
            "?systemsearch-0.table=System%2FHypervisor"
            "&systemsearch-0.operation=is"
        )
        check_systems_grid(b, present=[self.system], absent=[self.another_system])
