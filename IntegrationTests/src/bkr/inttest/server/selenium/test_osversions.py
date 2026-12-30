# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item, login
from bkr.server.model import Arch, OSMajor, OSMajorInstallOptions, OSVersion, session


class OSVersionsTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def open_page(self, osmajor):
        b = self.browser
        b.get(get_server_base() + "osversions/?q=osmajor:%s" % osmajor)
        b.find_element(By.XPATH, '//h1[text()="OS Versions"]')

    def open_osmajor_modal(self, osmajor):
        self.open_page(osmajor)
        self.browser.find_element(By.LINK_TEXT, osmajor).click()
        modal = self.browser.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/h3[text()="%s"]' % osmajor)
        modal.find_element(By.ID, "install_options_all")
        return modal

    def set_field(self, parent, name, value):
        parent.find_element(By.NAME, name).clear()
        parent.find_element(By.NAME, name).send_keys(value)

    def submit(self, modal):
        modal.find_element(By.TAG_NAME, "form").submit()

    def save(self, modal):
        self.submit(modal)
        self.browser.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

    def get_install_options(self, osmajor):
        with session.begin():
            session.expire_all()
            by_arch = OSMajor.by_name(osmajor).install_options_by_arch
            return {
                arch.arch if arch else None: (
                    options.ks_meta,
                    options.kernel_options,
                    options.kernel_options_post,
                )
                for arch, options in by_arch.items()
            }

    def test_menu_link_opens_os_versions_page(self):
        b = self.browser
        login(b)
        click_menu_item(b, "Admin", "OS Versions")
        b.find_element(By.XPATH, '//title[text()="OS Versions"]')
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody/tr/td[1]/a')

    # https://bugzilla.redhat.com/show_bug.cgi?id=972397
    def test_sorts_by_alias(self):
        osmajor = data_setup.unique_name("SortedLinux%s")
        with session.begin():
            data_setup.create_distro(osmajor=osmajor)
            OSMajor.by_name(osmajor).alias = "zzzlast"
        b = self.browser
        b.get(get_server_base() + "osversions/?sort_by=alias&order=desc")
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody/tr[1]/td[2][text()="zzzlast"]')
        b.find_element(By.XPATH, '//th/a[normalize-space(string(.))="Alias"]').click()
        b.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody/tr[1]/td[2][text()!="zzzlast" or not(text())]'
        )

    def test_edit_osmajor_install_options(self):
        osmajor = data_setup.unique_name("OptionsLinux%s")
        with session.begin():
            data_setup.create_distro_tree(osmajor=osmajor, arch="ia64")
            data_setup.create_distro_tree(osmajor=osmajor, arch="ppc64")
        login(self.browser)
        modal = self.open_osmajor_modal(osmajor)
        modal.find_element(By.ID, "install_options_ia64")
        fieldset = modal.find_element(By.ID, "install_options_all")
        self.set_field(fieldset, "ks_meta", "one")
        self.set_field(fieldset, "kernel_options", "two")
        self.set_field(fieldset, "kernel_options_post", "three")
        fieldset = modal.find_element(By.ID, "install_options_ppc64")
        self.set_field(fieldset, "ks_meta", "four")
        self.set_field(fieldset, "kernel_options", "five")
        self.set_field(fieldset, "kernel_options_post", "six")
        self.save(modal)
        self.assertEqual(
            {None: ("one", "two", "three"), "ppc64": ("four", "five", "six")},
            self.get_install_options(osmajor),
        )

        modal = self.open_osmajor_modal(osmajor)
        fieldset = modal.find_element(By.ID, "install_options_ppc64")
        self.assertEqual("four", fieldset.find_element(By.NAME, "ks_meta").get_attribute("value"))
        self.set_field(fieldset, "ks_meta", "something else")
        fieldset.find_element(By.NAME, "kernel_options").clear()
        self.save(modal)
        self.assertEqual(
            {None: ("one", "two", "three"), "ppc64": ("something else", "", "six")},
            self.get_install_options(osmajor),
        )

    def test_keeps_install_options_of_arch_without_trees(self):
        osmajor = data_setup.unique_name("KeepLinux%s")
        with session.begin():
            data_setup.create_distro_tree(osmajor=osmajor, arch="ia64")
            OSMajorInstallOptions.lazy_create(
                osmajor_id=OSMajor.by_name(osmajor).id, arch_id=Arch.by_name("s390x").id
            ).ks_meta = "kept"
        login(self.browser)
        modal = self.open_osmajor_modal(osmajor)
        modal.find_element(By.ID, "install_options_s390x")
        self.save(modal)
        self.assertEqual({"s390x": ("kept", "", "")}, self.get_install_options(osmajor))

    # https://bugzilla.redhat.com/show_bug.cgi?id=975644
    def test_edit_osmajor_alias(self):
        osmajor = data_setup.unique_name("AliasLinux%s")
        alias = data_setup.unique_name("aliaslinux%s")
        with session.begin():
            data_setup.create_distro_tree(osmajor=osmajor)
        login(self.browser)
        modal = self.open_osmajor_modal(osmajor)
        self.set_field(modal, "alias", alias)
        self.save(modal)
        self.browser.find_element(
            By.XPATH, '//tr[td[1]/a/text()="%s" and td[2]/text()="%s"]' % (osmajor, alias)
        )
        with session.begin():
            session.expire_all()
            self.assertEqual(alias, OSMajor.by_name(osmajor).alias)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173362
    def test_cannot_save_duplicate_alias(self):
        existing = "OrangeBucketLinux7"
        with session.begin():
            OSMajor.lazy_create(osmajor=existing).alias = "OBL7"
            data_setup.create_distro_tree(osmajor="YellowSpaceshipLinux1")
        login(self.browser)
        for alias in ("OBL7", existing):
            modal = self.open_osmajor_modal("YellowSpaceshipLinux1")
            self.set_field(modal, "alias", alias)
            self.submit(modal)
            self.assertIn(
                "Cannot save alias %s, it is already used by %s" % (alias, existing),
                modal.find_element(By.CLASS_NAME, "alert-error").text,
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173362
    def test_clearing_alias_stores_null(self):
        with session.begin():
            data_setup.create_distro_tree(osmajor="YellowSpaceshipLinux2")
            osmajor = OSMajor.by_name("YellowSpaceshipLinux2")
            osmajor.alias = "YSL2"
        login(self.browser)
        modal = self.open_osmajor_modal("YellowSpaceshipLinux2")
        modal.find_element(By.NAME, "alias").clear()
        self.save(modal)
        with session.begin():
            session.refresh(osmajor)
            self.assertIsNone(osmajor.alias)

    def test_edit_osversion_arches(self):
        osmajor = data_setup.unique_name("ArchesLinux%s")
        with session.begin():
            osversion = data_setup.create_distro(osmajor=osmajor, osminor="3").osversion
            osversion.arches = [Arch.by_name("ia64")]
            id = osversion.id
        b = self.browser
        login(b)
        self.open_page(osmajor)
        b.find_element(By.LINK_TEXT, "3").click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        ia64 = modal.find_element(By.CSS_SELECTOR, "input[value=ia64]")
        self.assertTrue(ia64.is_selected())
        ia64.click()
        for arch in ("ppc64", "x86_64"):
            modal.find_element(By.CSS_SELECTOR, "input[value=%s]" % arch).click()
        self.save(modal)
        b.find_element(
            By.XPATH, '//tr[td[1]/a/text()="%s" and td[4]/text()="ppc64 x86_64"]' % osmajor
        )
        with session.begin():
            session.expire_all()
            self.assertEqual(
                {"ppc64", "x86_64"}, {arch.arch for arch in OSVersion.by_id(id).arches}
            )

    def test_anonymous_can_only_view(self):
        with session.begin():
            data_setup.create_distro(osmajor="ReadOnlyLinux1")
        self.open_page("ReadOnlyLinux1")
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[tr/td[1]/text()="ReadOnlyLinux1" and not(.//a)]',
        )
