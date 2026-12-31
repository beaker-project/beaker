# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
import time

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    BootstrapSelect,
    login,
    logout,
    wait_for_ajax_loading,
)
from bkr.server.database import session
from bkr.server.model import (
    Arch,
    Hypervisor,
    Key_Value_Int,
    LabInfo,
    Provision,
    RecipeTask,
    SystemPool,
    SystemStatus,
)


class SystemViewTestWD(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.lab_controller = data_setup.create_labcontroller()
            self.system_owner = data_setup.create_user()
            self.unprivileged_user = data_setup.create_user(password="password")
            self.system = data_setup.create_system(
                lab_controller=self.lab_controller,
                owner=self.system_owner,
                status=SystemStatus.automated,
                arch="i386",
            )
            self.distro_tree = data_setup.create_distro_tree(lab_controllers=[self.lab_controller])
        self.browser = self.get_browser()

    # https://bugzilla.redhat.com/show_bug.cgi?id=987313
    def test_labinfo_not_visible_for_new_systems(self):
        b = self.browser
        login(b)
        b.get(get_server_base() + "view/%s" % self.system.fqdn)
        b.find_element(
            By.XPATH, '//ul[contains(@class, "system-nav") and not(.//a/text()="Lab Info")]'
        )

    def go_to_system_view(self, system=None, tab=None):
        if system is None:
            system = self.system
        b = self.browser
        b.get(get_server_base() + "view/%s" % system.fqdn)
        b.find_element(By.XPATH, '//title[normalize-space(text())="%s"]' % system.fqdn)
        if tab:
            b.find_element(
                By.XPATH, '//ul[contains(@class, "system-nav")]//a[text()="%s"]' % tab
            ).click()

    def test_system_view_condition_report(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Scheduler Settings")
        self.assertFalse(b.find_element(By.NAME, "status_reason").is_enabled())
        with session.begin():
            self.system.status = SystemStatus.broken
        self.go_to_system_view(tab="Scheduler Settings")
        self.assertTrue(b.find_element(By.NAME, "status_reason").is_enabled())

    # https://bugzilla.redhat.com/show_bug.cgi?id=631421
    def test_page_title_shows_fqdn(self):
        self.go_to_system_view()
        self.browser.find_element(By.XPATH, '//title[text()="%s"]' % self.system.fqdn)

    def test_rename_system(self):
        b = self.browser
        login(b)
        self.go_to_system_view()
        new_fqdn = "zx80.example.com"
        b.find_element(By.XPATH, '//h1/button[contains(text(), "Rename")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "fqdn").clear()
        modal.find_element(By.NAME, "fqdn").send_keys(new_fqdn)
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//h1[contains(text(), "%s")]' % new_fqdn)

    def test_rename_system_duplicate(self):
        existing_fqdn = "existingsystem.test-system-view"
        with session.begin():
            data_setup.create_system(fqdn=existing_fqdn)
        b = self.browser
        login(b)
        self.go_to_system_view()
        b.find_element(By.XPATH, '//h1/button[contains(text(), "Rename")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "fqdn").clear()
        modal.find_element(By.NAME, "fqdn").send_keys(existing_fqdn)
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertIn("already exists", modal.find_element(By.CLASS_NAME, "alert-error").text)
        modal.find_element(By.XPATH, './/button[contains(text(), "Rename")]')
        # check errors don't stack up
        # https://bugzilla.redhat.com/show_bug.cgi?id=1161373
        modal.find_element(By.TAG_NAME, "form").submit()
        modal.find_element(By.XPATH, './/button[contains(text(), "Rename")]')
        errors = modal.find_elements(By.CLASS_NAME, "alert-error")
        self.assertEqual(len(errors), 1, "Multiple errors: %r" % errors)

    def test_update_system(self):
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Details")
        tab = b.find_element(By.ID, "details")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        changes = {
            "vendor": "Sinclair",
            "model": "ZX80",
            "serial_number": "12345",
            "mac_address": "aa:bb:cc:dd:ee:ff",
        }
        for k, v in changes.items():
            modal.find_element(By.NAME, k).clear()
            modal.find_element(By.NAME, k).send_keys(v)
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        tab.find_element(By.XPATH, './/tr[th/text()="Vendor" and td/text()="Sinclair"]')
        tab.find_element(By.XPATH, './/tr[th/text()="Model" and td/text()="ZX80"]')
        tab.find_element(By.XPATH, './/tr[th/text()="Serial Number" and td/text()="12345"]')
        tab.find_element(
            By.XPATH, './/tr[th/text()="MAC Address" and td/text()="aa:bb:cc:dd:ee:ff"]'
        )
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)

    def test_submit_inventory_job(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Details")
        tab = b.find_element(By.ID, "details")
        tab.find_element(By.XPATH, './/button[normalize-space(string(.))="Scan"]').click()
        tab.find_element(
            By.XPATH, './/button[normalize-space(string(.))="Scan" and @disabled="disabled"]'
        )
        with session.begin():
            session.refresh(self.system)
            recipe = self.system.find_current_hardware_scan_recipe()
            recipe_id, status = recipe.id, recipe.status
        self.assertIn(
            "Hardware scan in progress: R:%s (%s)" % (recipe_id, status),
            tab.find_element(By.XPATH, '//div[contains(@class, "hardware-scan-status")]').text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1364311
    def test_scan_status_link_works(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Details")
        tab = b.find_element(By.ID, "details")
        tab.find_element(By.XPATH, './/button[normalize-space(string(.))="Scan"]').click()
        tab.find_element(
            By.XPATH, './/button[normalize-space(string(.))="Scan" and @disabled="disabled"]'
        )
        with session.begin():
            session.refresh(self.system)
            recipe_id = self.system.find_current_hardware_scan_recipe().id

        tab.find_element(By.XPATH, '//div[contains(@class, "hardware-scan-status")]/a').click()
        b.find_element(By.XPATH, '//title[contains(.,"R:%s")]' % recipe_id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=980352
    def test_condition_report_too_long(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Scheduler Settings")
        tab = b.find_element(By.ID, "scheduler-settings")
        BootstrapSelect(tab.find_element(By.NAME, "status")).select_by_visible_text("Broken")
        # The browser should prevent us from typing in more than 4000
        # characters. We populate the first 3999 characters using
        # execute_script because sending each key individually is too slow.
        # https://code.google.com/p/selenium/issues/detail?id=3732#c8
        b.execute_script('document.getElementById("status_reason").value = "%s"' % ("a" * 3999))
        b.find_element(By.NAME, "status_reason").send_keys("bbbbb")
        value = b.find_element(By.NAME, "status_reason").get_attribute("value")
        self.assertEqual(len(value), 4000)

    def test_rejects_fqdn_with_whitespace(self):
        b = self.browser
        login(b)
        self.go_to_system_view()
        b.find_element(By.XPATH, '//h1/button[contains(text(), "Rename")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "fqdn").clear()
        modal.find_element(By.NAME, "fqdn").send_keys("   lol   ")
        modal.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error,
        # but we should still be at the system rename modal
        modal.find_element(By.CSS_SELECTOR, "input[name=fqdn]:invalid")

    def test_rejects_malformed_fqdn(self):
        b = self.browser
        login(b)
        self.go_to_system_view()
        b.find_element(By.XPATH, '//h1/button[contains(text(), "Rename")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "fqdn").clear()
        modal.find_element(By.NAME, "fqdn").send_keys("lol...?")
        modal.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error,
        # but we should still be at the system rename modal
        modal.find_element(By.CSS_SELECTOR, "input[name=fqdn]:invalid")

    def test_rejects_non_ascii_chars_in_fqdn(self):
        b = self.browser
        login(b)
        self.go_to_system_view()
        b.find_element(By.XPATH, '//h1/button[contains(text(), "Rename")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "fqdn").clear()
        modal.find_element(By.NAME, "fqdn").send_keys("lööööl")
        modal.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error,
        # but we should still be at the system rename modal
        modal.find_element(By.CSS_SELECTOR, "input[name=fqdn]:invalid")

    def test_add_key_value(self):
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Key/Values")
        b.find_element(By.NAME, "key_name").send_keys("NR_DISKS")
        b.find_element(By.NAME, "key_value").send_keys("100")
        b.find_element(By.XPATH, '//div[@id="keys"]//button[normalize-space()="Add"]').click()
        b.find_element(
            By.XPATH,
            "//td[normalize-space(preceding-sibling::td[1]/text())"
            '="NR_DISKS" and '
            'normalize-space(text())="100"]',
        )
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)

    def test_remove_key_value(self):
        with session.begin():
            self.system.key_values_int.append(
                Key_Value_Int(data_setup.get_key_type("NR_DISKS"), 100)
            )
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Key/Values")
        b.find_element(
            By.XPATH,
            "//td[normalize-space(preceding-sibling::td[1]/text())"
            '="NR_DISKS" and '
            'normalize-space(text())="100"]',
        )
        b.find_element(
            By.XPATH, '//tr[td[1]="NR_DISKS" and td[2]="100"]//button[normalize-space()="Delete"]'
        ).click()
        b.find_element(By.XPATH, '//button[@type="button" and .//text()="OK"]').click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "bootstrap-growl") and contains(., "Key deleted NR_DISKS/100")]',
        )
        b.find_element(
            By.XPATH,
            '//div[@id="keys" and not(.//tr['
            'normalize-space(td[1]/text())="NR_DISKS" and '
            'normalize-space(td[2]/text())="100"])]',
        )
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)

    def test_adding_unknown_key_shows_an_error(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Key/Values")
        b.find_element(By.NAME, "key_name").send_keys("NOT_A_KEY")
        b.find_element(By.NAME, "key_value").send_keys("1")
        b.find_element(By.XPATH, '//div[@id="keys"]//button[normalize-space()="Add"]').click()
        self.assertIn(
            "Invalid key NOT_A_KEY", b.find_element(By.CSS_SELECTOR, "#keys .alert-error").text
        )

    def test_keys_and_labinfo_are_read_only_without_permission(self):
        with session.begin():
            self.system.key_values_int.append(
                Key_Value_Int(data_setup.get_key_type("NR_DISKS"), 100)
            )
            self.system.labinfo = LabInfo(weight=100)
        b = self.browser
        login(b, user=self.unprivileged_user.user_name, password="password")
        self.go_to_system_view(tab="Key/Values")
        b.find_element(
            By.XPATH, '//div[@id="keys" and .//td="NR_DISKS" and not(.//button) and not(.//input)]'
        )
        self.go_to_system_view(tab="Lab Info")
        weight = b.find_element(By.NAME, "weight")
        self.assertEqual("100", weight.get_attribute("value"))
        self.assertFalse(weight.is_enabled())
        b.find_element(By.XPATH, '//div[@id="labinfo" and not(.//button)]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1364311
    def test_link_to_pools_works(self):
        with session.begin():
            system = data_setup.create_system()
            pool = data_setup.create_system_pool()
            system.pools.append(pool)
        # as admin, assign the system to our test pool
        b = self.browser
        login(b)
        self.go_to_system_view(system=system, tab="Pools")
        b.find_element(
            By.XPATH,
            '//div[@id="list-system-pools"]/ul[@class="list-group system-pools-list"]/li/a',
        ).click()
        b.find_element(By.XPATH, '//title[normalize-space(text())="%s"]' % pool.name)

    def test_add_nonexistent_pool(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Pools")
        b.find_element(By.NAME, "pool").send_keys("rockpool")
        b.find_element(By.CLASS_NAME, "system-pool-add").submit()
        # confirmation modal should appear
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/p[text()="Pool does not exist. Create it?"]')
        modal.find_element(By.XPATH, './/button[text()="OK"]').click()
        b.find_element(
            By.XPATH, '//ul[@class="list-group system-pools-list"]/li[a/text()="rockpool"]'
        )
        with session.begin():
            session.expire_all()
            pool = SystemPool.by_name("rockpool")
            self.assertIn(pool, self.system.pools)

    def test_remove_pool(self):
        with session.begin():
            system = data_setup.create_system()
            pool = data_setup.create_system_pool()
            system.pools.append(pool)
            orig_date_modified = datetime.datetime(2020, 1, 1)
            system.date_modified = orig_date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(system=system, tab="Pools")
        b.find_element(By.LINK_TEXT, pool.name)
        # remove
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % pool.name).click()
        b.find_element(By.XPATH, '//div[@id="list-system-pools" and not(./ul/li)]')
        with session.begin():
            session.refresh(system)
            self.assertTrue(system.date_modified > orig_date_modified)

        # A pool owner or an user with edit permissions on a system can remove a system from a pool
        with session.begin():
            user = data_setup.create_user(password="password")
            system = data_setup.create_system(owner=user)
            system.pools.append(pool)
        logout(b)
        login(b, user=user.user_name, password="password")
        self.go_to_system_view(system=system, tab="Pools")
        b.find_element(By.LINK_TEXT, pool.name)
        # remove
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % pool.name).click()
        b.find_element(By.XPATH, '//div[@id="list-system-pools" and not(./ul/li)]')
        with session.begin():
            session.refresh(system)
            self.assertNotIn(pool, system.pools)

    def test_remove_pool_updates_active_access_policy(self):
        with session.begin():
            system = data_setup.create_system()
            pool = data_setup.create_system_pool()
            system.pools.append(pool)
            system.active_access_policy = pool.access_policy

        b = self.browser
        login(b)
        self.go_to_system_view(system=system, tab="Access Policy")
        self.assertTrue(
            b.find_element(
                By.XPATH,
                '//label[contains(string(.), "Use policy from pool:")]/input[@type="radio"]',
            ).is_selected()
        )
        # remove from pool
        self.go_to_system_view(system=system, tab="Pools")
        b.find_element(By.LINK_TEXT, pool.name)
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % pool.name).click()
        b.find_element(By.XPATH, '//div[@id="list-system-pools" and not(./ul/li)]')

        # check for the active access policy
        self.go_to_system_view(system=system, tab="Access Policy")
        # The system should be set to using its custom access policy
        self.assertTrue(
            b.find_element(
                By.XPATH,
                '//label[contains(string(.), "Use custom access policy")]/input[@type="radio"]',
            ).is_selected()
        )

    def test_unprivileged_user_cannot_see_power_settings(self):
        with session.begin():
            self.system.power.power_passwd = "midnight"
        b = self.browser
        login(b, self.unprivileged_user.user_name, "password")
        self.go_to_system_view(tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        self.assertEqual(
            tab.find_element(By.CLASS_NAME, "alert-info").text,
            "You do not have permission to view power configuration for this system.",
        )
        self.assertNotIn("midnight", tab.text)

    def test_power_quiescent_default_value(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            system = data_setup.create_system(lab_controller=lc, with_power=False)
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        period = tab.find_element(By.NAME, "power_quiescent_period").get_attribute("value")
        self.assertEqual(period, str(5))

    def test_update_power_invalid_quiescent_period(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        # Empty value
        tab.find_element(By.NAME, "power_quiescent_period").clear()
        tab.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error
        tab.find_element(By.CSS_SELECTOR, "input[name=power_quiescent_period]:invalid")

        # Non int value
        tab.find_element(By.NAME, "power_quiescent_period").send_keys("nonint")
        tab.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error
        tab.find_element(By.CSS_SELECTOR, "input[name=power_quiescent_period]:invalid")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1070561
    # https://bugzilla.redhat.com/show_bug.cgi?id=1152887
    def test_add_power_with_blank_address(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            system = data_setup.create_system(lab_controller=lc, with_power=False)
        b = self.browser
        login(b)
        self.go_to_system_view(system, tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        BootstrapSelect(tab.find_element(By.NAME, "power_type")).select_by_visible_text("ilo")
        self.assertEqual(tab.find_element(By.NAME, "power_address").get_attribute("value"), "")
        tab.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error
        tab.find_element(By.CSS_SELECTOR, "input[name=power_address]:invalid")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1209736
    def test_power_settings_with_closing_script_tag(self):
        bad_value = "lols</script>HAX"
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        tab.find_element(By.NAME, "power_password").clear()
        tab.find_element(By.NAME, "power_password").send_keys(bad_value)
        tab.find_element(By.TAG_NAME, "form").submit()
        # wait for changes to save
        tab.find_element(By.XPATH, './/button[text()="Save Changes"]')
        # re-open the page and make sure it renders properly
        self.go_to_system_view(tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        self.assertEqual(
            tab.find_element(By.NAME, "power_password").get_attribute("value"), bad_value
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1386074
    def test_new_power_settings_saved_twice(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=self.lab_controller, with_power=False)
        b = self.browser
        login(b)
        self.go_to_system_view(system=system, tab="Power Settings")
        tab = b.find_element(By.ID, "power-settings")
        BootstrapSelect(tab.find_element(By.NAME, "power_type")).select_by_visible_text("ilo")
        tab.find_element(By.NAME, "power_address").send_keys("nowhere")
        tab.find_element(By.TAG_NAME, "form").submit()
        # Wait for request to complete
        tab.find_element(By.XPATH, './/button[text()="Save Changes"]')
        # Change power settings and save them again
        tab.find_element(By.NAME, "power_address").clear()
        tab.find_element(By.NAME, "power_address").send_keys("somewhere")
        tab.find_element(By.TAG_NAME, "form").submit()
        # Wait for request to complete
        tab.find_element(By.XPATH, './/button[text()="Save Changes"]')
        # There should be no error div
        tab.find_element(
            By.XPATH, './/div[@class="sync-status" and not(.//div[contains(@class, "alert")])]'
        )
        # Database should be updated
        with session.begin():
            # session.refresh(system.power)
            self.assertEqual(system.power.power_address, "somewhere")

    def add_install_options(self, osmajor="All", osminor="All", **options):
        b = self.browser
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(osmajor)
        Select(b.find_element(By.NAME, "osminor")).select_by_visible_text(osminor)
        for name, value in options.items():
            b.find_element(By.NAME, name).send_keys(value)
        b.find_element(By.XPATH, '//div[@id="install"]//button[normalize-space()="Add"]').click()

    def check_install_options(self, level, name, ks_meta):
        self.browser.find_element(
            By.XPATH,
            '//div[@id="install"]//tr[th="%s" and td="%s"]'
            '/following-sibling::tr[1][th="Kickstart Metadata" and td="%s"]'
            % (level, name, ks_meta),
        )

    def test_add_install_options(self):
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Install Options")
        self.add_install_options(
            ks_meta="skipx asdflol",
            kernel_options="init=/bin/true",
            kernel_options_post="vga=0x31b",
        )
        self.check_install_options("Architecture", "i386", "skipx asdflol")
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)
            provision = self.system.provisions[self.distro_tree.arch]
            self.assertEqual(
                ("skipx asdflol", "init=/bin/true", "vga=0x31b"),
                (provision.ks_meta, provision.kernel_options, provision.kernel_options_post),
            )

    def test_install_options_for_family_and_update(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Install Options")
        self.add_install_options("DansAwesomeLinux6", "9", ks_meta="forupdate")
        self.check_install_options("Architecture", "i386", "")
        self.check_install_options("Family", "DansAwesomeLinux6", "")
        self.check_install_options("Update", "DansAwesomeLinux6.9", "forupdate")
        self.add_install_options("DansAwesomeLinux6", ks_meta="forfamily")
        self.check_install_options("Family", "DansAwesomeLinux6", "forfamily")
        self.check_install_options("Update", "DansAwesomeLinux6.9", "forupdate")
        self.add_install_options("DansAwesomeLinux6", "9", ks_meta="changed")
        self.check_install_options("Update", "DansAwesomeLinux6.9", "changed")
        self.delete_install_options("Family")
        b.find_element(
            By.XPATH,
            '//div[@id="install"]//table[@class="table" and not(.//th="Family") '
            'and not(.//th="Update")]//th[text()="Architecture"]',
        )

    def test_adding_empty_install_options_shows_an_error(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Install Options")
        self.add_install_options()
        self.assertEqual(
            "No install options given",
            b.find_element(By.CSS_SELECTOR, "#install .alert-error").text,
        )

    def test_install_options_are_read_only_without_permission(self):
        with session.begin():
            self.system.provisions[self.distro_tree.arch] = Provision(
                arch=self.distro_tree.arch, ks_meta="readonly"
            )
        b = self.browser
        login(b, user=self.unprivileged_user.user_name, password="password")
        self.go_to_system_view(tab="Install Options")
        self.check_install_options("Architecture", "i386", "readonly")
        b.find_element(By.XPATH, '//div[@id="install" and not(.//button) and not(.//input)]')

    def delete_install_options(self, level):
        b = self.browser
        b.find_element(By.XPATH, '//div[@id="install"]//tr[th="%s"]//button' % level).click()
        b.find_element(By.XPATH, '//button[@type="button" and .//text()="OK"]').click()

    def test_delete_install_options(self):
        with session.begin():
            self.system.provisions[self.distro_tree.arch] = Provision(
                arch=self.distro_tree.arch,
                ks_meta="some_ks_meta_var=1",
                kernel_options="some_kernel_option=1",
                kernel_options_post="some_kernel_option=2",
            )
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Install Options")
        self.delete_install_options("Architecture")
        b.find_element(By.XPATH, '//div[@id="install" and not(.//th="Architecture")]')
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)
            self.assertTrue(self.distro_tree.arch not in self.system.provisions)
            self.assertEqual(self.system.activity[0].action, "Removed")
            self.assertEqual(
                self.system.activity[0].field_name, "InstallOption:kernel_options_post:i386"
            )
            self.assertEqual(self.system.activity[1].action, "Removed")
            self.assertEqual(
                self.system.activity[1].field_name, "InstallOption:kernel_options:i386"
            )
            self.assertEqual(self.system.activity[2].action, "Removed")
            self.assertEqual(self.system.activity[2].field_name, "InstallOption:ks_meta:i386")

    def test_update_labinfo(self):
        with session.begin():
            # Due to bz987313 system must have existing lab info
            self.system.labinfo = LabInfo(weight=100)
        orig_date_modified = self.system.date_modified
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Lab Info")
        changes = {
            "orig_cost": "1,000.00",
            "curr_cost": "500.00",
            "dimensions": "1x1x1",
            "weight": "50",
            "wattage": "500",
            "cooling": "1",
        }
        for k, v in changes.items():
            b.find_element(By.NAME, k).clear()
            b.find_element(By.NAME, k).send_keys(v)
        b.find_element(By.XPATH, '//button[text()="Save Lab Info Changes"]').click()
        b.find_element(
            By.XPATH, '//div[contains(@class, "bootstrap-growl") and contains(., "Saved Lab Info")]'
        )
        self.go_to_system_view(tab="Lab Info")
        for k, v in changes.items():
            self.assertEqual(b.find_element(By.NAME, k).get_attribute("value"), v)
        with session.begin():
            session.refresh(self.system)
            self.assertTrue(self.system.date_modified > orig_date_modified)

    def test_cannot_set_owner_to_invalid_user(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Owner")
        tab = b.find_element(By.ID, "owner")
        tab.find_element(By.XPATH, './/button[contains(text(), "Change")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "user_name").send_keys("$!7676")
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertIn("No such user", modal.find_element(By.CLASS_NAME, "alert-error").text)
        modal.find_element(By.XPATH, './/button[contains(text(), "Save changes")]')
        # check errors don't stack up
        # https://bugzilla.redhat.com/show_bug.cgi?id=1161373
        modal.find_element(By.TAG_NAME, "form").submit()
        modal.find_element(By.XPATH, './/button[contains(text(), "Save changes")]')
        errors = modal.find_elements(By.CLASS_NAME, "alert-error")
        self.assertEqual(len(errors), 1, "Multiple errors: %r" % errors)

    # https://bugzilla.redhat.com/show_bug.cgi?id=691796
    def test_cannot_set_owner_to_none(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Owner")
        tab = b.find_element(By.ID, "owner")
        tab.find_element(By.XPATH, './/button[contains(text(), "Change")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "user_name").clear()
        modal.find_element(By.TAG_NAME, "form").submit()
        # we can't actually check the HTML5 validation error,
        # but we should still be at the system modal
        modal.find_element(By.CSS_SELECTOR, "input[name=user_name]:required")
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(self.system.owner, self.system_owner)

    # https://bugzilla.redhat.com/show_bug.cgi?id=664482
    def test_cannot_change_lab_controller_while_system_in_use(self):
        with session.begin():
            system = data_setup.create_system(
                lab_controller=self.lab_controller, status=SystemStatus.manual
            )
            system.reserve_manually(service="testdata", user=data_setup.create_user())
        b = self.browser
        login(b)
        self.go_to_system_view(system=system, tab="Essentials")
        tab = b.find_element(By.ID, "essentials")
        BootstrapSelect(b.find_element(By.NAME, "lab_controller_id")).select_by_visible_text(
            "(none)"
        )
        tab.find_element(By.XPATH, './/button[text()="Save Changes"]').click()
        self.assertIn(
            "Unable to change lab controller while system is in use (return the system first)",
            tab.find_element(By.CLASS_NAME, "alert-error").text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1309059
    def test_removed_lab_controllers_are_not_visible(self):
        with session.begin():
            lab_controller = data_setup.create_labcontroller()
            lab_controller.removed = utcnow()
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Essentials")
        tab = b.find_element(By.ID, "essentials")
        options = BootstrapSelect(b.find_element(By.NAME, "lab_controller_id")).options
        self.assertNotIn(lab_controller.fqdn, options)

    # https://bugzilla.redhat.com/show_bug.cgi?id=714974
    def test_change_hypervisor(self):
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Details")
        tab = b.find_element(By.ID, "details")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        Select(modal.find_element(By.NAME, "hypervisor")).select_by_visible_text("KVM")
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        tab.find_element(By.XPATH, './/tr[th/text()="Host Hypervisor" and td/text()="KVM"]')
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(self.system.hypervisor, Hypervisor.by_name("KVM"))

    # https://bugzilla.redhat.com/show_bug.cgi?id=833275
    def test_exclude_by_architecture(self):
        # Uses the default distro tree which goes by the name
        # of DansAwesomeLinux created in setUp()

        with session.begin():
            # append the x86_64 architecture to the system
            self.system.arch.append(Arch.by_name("x86_64"))

            # set up the distro tree for x86_64
            distro_tree = data_setup.create_distro_tree(arch="x86_64")
            self.system.provisions[distro_tree.arch] = Provision(arch=distro_tree.arch)

        b = self.browser
        login(b)
        self.go_to_system_view(tab="Excluded Families")

        # simulate the label click for i386
        # click the major version to open the submenu, wait for it to open, and then click the osversion
        b.find_element(
            By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="DansAwesomeLinux6"]/i'
        ).click()
        time.sleep(0.42)
        b.find_element(
            By.XPATH, '//div[@id="arch-i386"]//span[text()="DansAwesomeLinux6.9"]'
        ).click()

        # Now check if the appropriate checkbox was selected
        self.assertTrue(
            b.find_element(
                By.XPATH,
                '//input[@name="excluded_families_subsection.i386" and @value="%s"]'
                % self.distro_tree.distro.osversion,
            ).is_selected()
        )
        self.assertFalse(
            b.find_element(
                By.XPATH,
                '//input[@name="excluded_families_subsection.x86_64" and @value="%s"]'
                % self.distro_tree.distro.osversion,
            ).is_selected()
        )

        # Uncheck the i386 checkbox
        b.find_element(
            By.XPATH,
            '//input[@name="excluded_families_subsection.i386" and @value="%s"]'
            % self.distro_tree.distro.osversion,
        ).click()

        # Change the tab and simulate the label click for x86_64
        b.find_element(By.ID, "x86_64-tab").click()
        b.find_element(
            By.XPATH, '//div[@id="arch-x86_64"]//div[@data-osmajor="DansAwesomeLinux6"]/i'
        ).click()
        time.sleep(0.42)
        b.find_element(
            By.XPATH, '//div[@id="arch-x86_64"]//span[text()="DansAwesomeLinux6.9"]'
        ).click()

        # Now check if the appropriate checkbox was selected
        self.assertTrue(
            b.find_element(
                By.XPATH,
                '//input[@name="excluded_families_subsection.x86_64" and @value="%s"]'
                % self.distro_tree.distro.osversion,
            ).is_selected()
        )
        self.assertFalse(
            b.find_element(
                By.XPATH,
                '//input[@name="excluded_families_subsection.i386" and @value="%s"]'
                % self.distro_tree.distro.osversion,
            ).is_selected()
        )

    def test_exclude_all(self):
        # view excluded families
        b = self.browser
        login(b)
        # navigate to the correct tabs
        self.go_to_system_view(tab="Excluded Families")
        tab = b.find_element(By.ID, "exclude")
        # simulate click of exclude all button
        tab.find_element(By.CLASS_NAME, "toggle-all").click()
        # find all major rel checkboxes
        checkboxes = b.find_elements(By.CLASS_NAME, "majorCheckbox")
        # assert all clicks are correct
        assert all([i.is_selected() for i in checkboxes])

    def test_exclude_filter(self):
        # Creates more distro trees to apply the filter on
        with session.begin():
            distro_names = ["RenansAwesomeLinux3", "AnyOtherLinux0"]
            for distro_name in distro_names:
                data_setup.create_distro_tree(
                    osmajor=distro_name, osminor="2", lab_controllers=[self.lab_controller]
                )
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Excluded Families")

        # type a string in the filter input field
        input_filter = b.find_element(By.CSS_SELECTOR, "div.filter input").send_keys("awe")
        # check if the matching majors are being shown
        b.find_element(
            By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="DansAwesomeLinux6"]/i'
        ).click()
        b.find_element(
            By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="RenansAwesomeLinux3"]/i'
        ).click()
        # check if the non-matching majors are not being shown
        self.assertFalse(
            b.find_element(
                By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="AnyOtherLinux0"]/i'
            ).is_displayed()
        )

    def test_exclude_families_and_versions(self):
        with session.begin():
            data_setup.create_distro_tree(osmajor="WholeFamilyLinux1", osminor="0")
            data_setup.create_distro_tree(osmajor="WholeFamilyLinux1", osminor="1")
        b = self.browser
        login(b)

        def checkbox(osmajor, osminor=None):
            family = b.find_element(
                By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="%s"]' % osmajor
            )
            if osminor is None:
                return family.find_element(By.CLASS_NAME, "majorCheckbox")
            return family.find_element(By.XPATH, './/input[@data-osminor="%s"]' % osminor)

        def open_versions(osmajor):
            b.find_element(
                By.XPATH, '//div[@id="arch-i386"]//div[@data-osmajor="%s"]/i' % osmajor
            ).click()
            b.find_element(
                By.XPATH,
                '//div[@id="arch-i386"]//div[@data-osmajor="%s"]'
                '/ul[contains(@class, "in") and not(contains(@class, "collapsing"))]' % osmajor,
            )

        def save():
            b.find_element(By.XPATH, '//button[text()="Save Exclude Changes"]').click()
            b.find_element(
                By.XPATH,
                '//div[contains(@class, "bootstrap-growl") and '
                'contains(., "Saved Excluded Families")]',
            )
            self.go_to_system_view(tab="Excluded Families")

        self.go_to_system_view(tab="Excluded Families")
        open_versions("WholeFamilyLinux1")
        checkbox("WholeFamilyLinux1", "1").click()
        checkbox("WholeFamilyLinux1").click()
        self.assertFalse(checkbox("WholeFamilyLinux1", "1").is_selected())
        open_versions("DansAwesomeLinux6")
        checkbox("DansAwesomeLinux6", "9").click()
        save()
        self.assertTrue(checkbox("WholeFamilyLinux1").is_selected())
        self.assertFalse(checkbox("DansAwesomeLinux6").is_selected())
        self.assertTrue(checkbox("DansAwesomeLinux6", "9").is_selected())
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(
                ["WholeFamilyLinux1"], [e.osmajor.osmajor for e in self.system.excluded_osmajor]
            )
            self.assertEqual(
                [self.distro_tree.distro.osversion],
                [e.osversion for e in self.system.excluded_osversion],
            )
        checkbox("WholeFamilyLinux1").click()
        save()
        self.assertFalse(checkbox("WholeFamilyLinux1").is_selected())
        self.assertTrue(checkbox("DansAwesomeLinux6", "9").is_selected())

    def test_toggle_one_arch_or_category(self):
        with session.begin():
            self.system.arch.append(Arch.by_name("x86_64"))
            data_setup.create_distro_tree(osmajor="Fedora90", osminor="0")
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Excluded Families")

        def checked(arch, osmajor):
            return b.find_element(
                By.XPATH,
                '//div[@id="arch-%s"]//div[@data-osmajor="%s"]'
                '//input[@class="majorCheckbox"]' % (arch, osmajor),
            ).is_selected()

        b.find_element(By.XPATH, '//div[@id="arch-i386"]//div[span="Fedora"]/button').click()
        self.assertTrue(checked("i386", "Fedora90"))
        self.assertFalse(checked("i386", "DansAwesomeLinux6"))
        b.find_element(By.ID, "x86_64-tab").click()
        b.find_element(By.XPATH, '//button[text()="Toggle x86_64"]').click()
        self.assertTrue(checked("x86_64", "Fedora90"))
        self.assertTrue(checked("x86_64", "DansAwesomeLinux6"))
        self.assertFalse(checked("i386", "DansAwesomeLinux6"))

    def test_excluded_families_are_read_only_without_permission(self):
        b = self.browser
        login(b, user=self.unprivileged_user.user_name, password="password")
        self.go_to_system_view(tab="Excluded Families")
        b.find_element(
            By.XPATH,
            '//div[@id="exclude" and .//input[@disabled] and '
            'not(.//div[@class="os-family"]//input[not(@disabled)]) and '
            'not(.//button[contains(text(), "Toggle") or contains(text(), "Save")])]',
        )

    def test_can_sort_activity_grid(self):
        with session.begin():
            self.system.record_activity(service="testdata", field="status_reason", new="aaa")
            self.system.record_activity(service="testdata", field="status_reason", new="bbb")
            self.system.record_activity(service="testdata", field="status_reason", new="ccc")
        b = self.browser
        login(b)
        self.go_to_system_view(self.system, tab="Activity")
        tab = b.find_element(By.ID, "history")
        table = tab.find_element(By.TAG_NAME, "table")
        column = 7  # New Value
        # by default the grid is sorted by id descending
        cell_values = [
            table.find_element(By.XPATH, "tbody/tr[%d]/td[%d]" % (row, column)).text
            for row in [1, 2, 3]
        ]
        self.assertEqual(cell_values, ["ccc", "bbb", "aaa"])
        # sort by New Value column
        table.find_element(By.XPATH, 'thead/tr/th[%d]/a[text()="New Value"]' % column).click()
        # wait for the sort indicator in the column header to appear
        table.find_element(By.XPATH, 'thead/tr/th[%d][contains(@class, "ascending")]' % column)
        # wait for the data loading indicator to disappear
        wait_for_ajax_loading(b, "loading-overlay")
        cell_values = [
            table.find_element(By.XPATH, "tbody/tr[%d]/td[%d]" % (row, column)).text
            for row in [1, 2, 3]
        ]
        self.assertEqual(cell_values, ["aaa", "bbb", "ccc"])

    def test_can_filter_activity_grid(self):
        with session.begin():
            self.system.record_activity(service="testdata", field="status_reason", new="Simon says")
            self.system.record_activity(
                service="testdata", field="status_reason", new="Archer says"
            )
        b = self.browser
        login(b)
        self.go_to_system_view(self.system, tab="Activity")
        tab = b.find_element(By.ID, "history")
        tab.find_element(By.XPATH, './/input[@type="search"]').send_keys('"Simon says"\n')
        tab.find_element(
            By.XPATH,
            './/table[contains(@class, "table") and '
            'not(.//td[7]/text()="Archer says") and '
            './/td[7]/text()="Simon says"]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_sort_executed_tasks_grid(self):
        self.browser = self.get_browser()
        with session.begin():
            job1 = data_setup.create_completed_job(system=self.system)
            job2 = data_setup.create_completed_job(system=self.system)
            job3 = data_setup.create_running_job(system=self.system)
        b = self.browser
        login(b)
        self.go_to_system_view(self.system, tab="Executed Tasks")
        tab = b.find_element(By.ID, "tasks")
        table = tab.find_element(By.TAG_NAME, "table")
        column = 1  # Run ID
        # by default the grid is sorted by id descending
        cell_values = [
            table.find_element(By.XPATH, "tbody/tr[%d]/td[%d]/a" % (row, column)).text
            for row in [1, 2, 3]
        ]
        self.assertEqual(
            cell_values,
            [
                job3.recipesets[0].recipes[0].tasks[0].t_id,
                job2.recipesets[0].recipes[0].tasks[0].t_id,
                job1.recipesets[0].recipes[0].tasks[0].t_id,
            ],
        )
        # sort by Run ID column
        table.find_element(By.XPATH, 'thead/tr/th[%d]/a[text()="Run ID"]' % column).click()
        # wait for the sort indicator in the column header to appear
        table.find_element(By.XPATH, 'thead/tr/th[%d][contains(@class, "ascending")]' % column)
        # wait for the data loading indicator to disappear
        wait_for_ajax_loading(b, "loading-overlay")
        cell_values = [
            table.find_element(By.XPATH, "tbody/tr[%d]/td[%d]/a" % (row, column)).text
            for row in [1, 2, 3]
        ]
        self.assertEqual(
            cell_values,
            [
                job1.recipesets[0].recipes[0].tasks[0].t_id,
                job2.recipesets[0].recipes[0].tasks[0].t_id,
                job3.recipesets[0].recipes[0].tasks[0].t_id,
            ],
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122464
    def test_can_filter_executed_tasks_grid(self):
        with session.begin():
            data_setup.create_completed_job(system=self.system, distro_tree=self.distro_tree)
            dt = data_setup.create_distro_tree()
            data_setup.create_completed_job(system=self.system, distro_tree=dt)
        b = self.browser
        login(b)
        self.go_to_system_view(self.system, tab="Executed Tasks")
        tab = b.find_element(By.ID, "tasks")
        tab.find_element(By.XPATH, './/input[@type="search"]').send_keys(
            '"%s"\n' % self.distro_tree.distro.name
        )
        tab.find_element(
            By.XPATH,
            './/table[contains(@class, "table") and '
            'not(.//td[3]/a[contains(text(), "%s")]) and '
            './/td[3]/a[contains(text(), "%s")]]' % (dt.distro.name, self.distro_tree.distro.name),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1232979
    def test_external_task_name_on_executed_tasks_grid(self):
        with session.begin():
            recipe = data_setup.create_recipe(task_name="/distribution/check-install")
            external_task = RecipeTask.from_fetch_url(
                url="git://example.com/externaltasks/example#master", subdir="examples"
            )
            recipe.tasks.extend([external_task])
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe, system=self.system)
        b = self.browser
        login(b)
        self.go_to_system_view(self.system, tab="Executed Tasks")
        tab = b.find_element(By.ID, "tasks")
        tab.find_element(
            By.XPATH,
            './/table[contains(@class, "table") and '
            'normalize-space(.//td[2]/text())="%s"]' % external_task.name,
        )

    def test_add_cc(self):
        with session.begin():
            self.system.cc = []
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Owner")
        tab = b.find_element(By.ID, "owner")
        tab.find_element(By.NAME, "cc").send_keys("roy.baty@pkd.com")
        tab.find_element(By.CLASS_NAME, "cc-add").submit()
        tab.find_element(By.XPATH, './/li[contains(text(), "roy.baty@pkd.com")]')
        tab.find_element(By.NAME, "cc").send_keys("deckard@police.gov")
        tab.find_element(By.CLASS_NAME, "cc-add").submit()
        tab.find_element(By.XPATH, './/li[contains(text(), "deckard@police.gov")]')
        tab.find_element(By.XPATH, './/li[contains(text(), "roy.baty@pkd.com")]')
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(set(self.system.cc), set(["roy.baty@pkd.com", "deckard@police.gov"]))
            self.assertEqual(self.system.activity[0].field_name, "Cc")
            self.assertEqual(self.system.activity[0].service, "HTTP")
            self.assertEqual(self.system.activity[0].action, "Added")
            self.assertEqual(self.system.activity[0].new_value, "deckard@police.gov")
            self.assertEqual(self.system.activity[1].field_name, "Cc")
            self.assertEqual(self.system.activity[1].service, "HTTP")
            self.assertEqual(self.system.activity[1].action, "Added")
            self.assertEqual(self.system.activity[1].new_value, "roy.baty@pkd.com")

    def test_remove_cc(self):
        with session.begin():
            self.system.cc = ["roy.baty@pkd.com", "deckard@police.gov"]
        b = self.browser
        login(b)
        self.go_to_system_view(tab="Owner")
        tab = b.find_element(By.ID, "owner")
        tab.find_element(
            By.XPATH,
            './/li[contains(text(), "roy.baty@pkd.com")]/button[contains(text(), "Remove")]',
        ).click()
        tab.find_element(By.XPATH, './/ul[not(./li[contains(text(), "roy.baty@pkd.com")])]')
        tab.find_element(
            By.XPATH,
            './/li[contains(text(), "deckard@police.gov")]/button[contains(text(), "Remove")]',
        ).click()
        tab.find_element(By.XPATH, './/ul[not(./li[contains(text(), "deckard@police.gov")])]')
        with session.begin():
            session.refresh(self.system)
            self.assertEqual(self.system.cc, [])
            self.assertEqual(self.system.activity[0].field_name, "Cc")
            self.assertEqual(self.system.activity[0].service, "HTTP")
            self.assertEqual(self.system.activity[0].action, "Removed")
            self.assertEqual(self.system.activity[0].old_value, "deckard@police.gov")
            self.assertEqual(self.system.activity[1].field_name, "Cc")
            self.assertEqual(self.system.activity[1].service, "HTTP")
            self.assertEqual(self.system.activity[1].action, "Removed")
            self.assertEqual(self.system.activity[1].old_value, "roy.baty@pkd.com")
