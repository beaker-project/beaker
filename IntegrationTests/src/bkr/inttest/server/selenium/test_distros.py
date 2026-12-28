
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from bkr.server.database import session
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, delete_and_confirm
from bkr.inttest import data_setup, with_transaction, get_server_base

def go_to_distro_view(browser, distro):
    browser.get(get_server_base() + 'distros/view?id=%s' % distro.id)

class DistroViewTest(WebDriverTestCase):

    @with_transaction
    def setUp(self):
        self.distro = data_setup.create_distro()
        self.distro.tags.append(u'SAD')
        self.user = data_setup.create_user(password=u'distro')
        self.browser = self.get_browser()

    def test_can_add_tag_to_distro(self):
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        b.find_element_by_id('tags_tag_text').send_keys('HAPPY')
        b.find_element_by_link_text('Add').click()
        self.assertEqual(b.find_element_by_class_name('flash').text,
                'Added Tag HAPPY')
        b.find_element_by_xpath(
                '//td[normalize-space(text())="HAPPY"]')
        with session.begin():
            session.refresh(self.distro)
            activity = self.distro.activity[0]
            self.assertEqual(activity.field_name, u'Tag')
            self.assertEqual(activity.service, u'WEBUI')
            self.assertEqual(activity.action, u'Added')
            self.assertEqual(activity.old_value, None)
            self.assertEqual(activity.new_value, u'HAPPY')

    def test_tag_field_completes_existing_tags(self):
        with session.begin():
            tag = data_setup.unique_name(u'COMPLETE%s')
            data_setup.create_distro(tags=[tag])
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        b.find_element_by_id('tags_tag_text').send_keys(tag[:-1])
        b.find_element_by_xpath('//span[@id="autoCompleteResultstags_tag"]'
                                '//span[text()="%s"]' % tag).click()
        b.find_element_by_link_text('Add').click()
        self.assertEqual(b.find_element_by_class_name('flash').text,
                         'Added Tag %s' % tag)

    def test_can_remove_tag_from_distro(self):
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        delete_and_confirm(b, '//td[normalize-space(preceding-sibling::td[1]/text())="SAD"]')
        self.assertEqual(b.find_element_by_class_name('flash').text,
                'Removed Tag SAD')
        b.find_element_by_xpath('//div[@class="tags"]//table[not('
                './/td[normalize-space(text())="SAD"])]')
        with session.begin():
            session.refresh(self.distro)
            self.assertTrue(u'SAD' not in self.distro.tags)
        with session.begin():
            session.refresh(self.distro)
            activity = self.distro.activity[0]
            self.assertEqual(activity.field_name, u'Tag')
            self.assertEqual(activity.service, u'WEBUI')
            self.assertEqual(activity.action, u'Removed')
            self.assertEqual(activity.old_value, u'SAD')
            self.assertEqual(activity.new_value, None)

    def test_non_admin_user_cannot_add_tag(self):
        b = self.browser
        login(b, self.user.user_name, 'distro')
        go_to_distro_view(b, self.distro)
        b.find_element_by_xpath('//div[@class="tags" and not(.//a)]')

        response = requests.get(get_server_base() +
                'distros/save_tag?id=%s&tag.text=HAPPY' % self.distro.id)
        self.assertEqual(response.status_code, 403)

    def test_non_admin_user_cannot_remove_tag(self):
        b = self.browser
        login(b, self.user.user_name, 'distro')
        go_to_distro_view(b, self.distro)
        b.find_element_by_xpath('//div[@class="tags" and not(.//a)]')

        response = requests.get(get_server_base() +
                'distros/tag_remove?id=%s&tag=SAD' % self.distro.id)
        self.assertEqual(response.status_code, 403)

    # https://bugzilla.redhat.com/show_bug.cgi?id=830940
    def test_provision_links_arent_shown_for_expired_trees(self):
        with session.begin():
            not_expired_tree = data_setup.create_distro_tree(
                    distro=self.distro, variant=u'Client')
            expired_tree = data_setup.create_distro_tree(
                    distro=self.distro, variant=u'Server')
            session.flush()
            expired_tree.lab_controller_assocs[:] = []
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        self.assertEqual(b.find_element_by_xpath(
                '//table//tr[td[1]/a/text()="%s"]/td[4]'
                % not_expired_tree.id).text,
                'Provision')
        self.assertEqual(b.find_element_by_xpath(
                '//table//tr[td[1]/a/text()="%s"]/td[4]'
                % expired_tree.id).text,
                '')
