# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server.database import session
from six.moves import urllib

import requests

from bkr.inttest import data_setup, with_transaction, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login


class LoginTest(WebDriverTestCase):
    password = u'password'

    @with_transaction
    def setUp(self):
        self.user = data_setup.create_user(password=self.password)
        self.browser = self.get_browser()

    def test_message_when_permissions_insufficient(self):
        b = self.browser
        login(b, self.user.user_name, self.password)
        b.get(get_server_base() + 'configuration')
        b.find_element_by_xpath('//title[text() = "Forbidden"]')
        self.assertEqual(b.find_element_by_css_selector('#reasons').text,
                         'Not member of group: admin')

    # https://bugzilla.redhat.com/show_bug.cgi?id=660527
    # https://bugzilla.redhat.com/show_bug.cgi?id=1380600
    def test_logging_in_takes_you_back_to_where_you_started(self):
        with session.begin():
            system = data_setup.create_system()

        # Go to the system page
        b = self.browser
        b.get(get_server_base() + '?q=fqdn:%s' % system.fqdn)
        b.find_element_by_link_text(system.fqdn).click()
        b.find_element_by_xpath('//title[text()="%s"]' % system.fqdn)

        # Click log in, and fill in details
        b.find_element_by_link_text('Log in').click()
        b.find_element_by_name('user_name').send_keys(self.user.user_name)
        b.find_element_by_name('password').send_keys(self.password)
        b.find_element_by_name('login').click()

        # We should be back at the system page
        b.find_element_by_xpath('//title[text()="%s"]' % system.fqdn)

    # https://bugzilla.redhat.com/show_bug.cgi?id=663277
    def test_NestedVariablesFilter_redirect(self):
        b = self.browser
        # Open jobs/mine (which requires login) with some funky params
        b.get(get_server_base() + 'jobs/mine?'
                                  'jobsearch-0.table=Status&'
                                  'jobsearch-0.operation=is+not&'
                                  'jobsearch-0.value=Completed&'
                                  'jobsearch-1.table=Status&'
                                  'jobsearch-1.operation=is+not&'
                                  'jobsearch-1.value=Cancelled')
        # Fill in the login form
        b.find_element_by_name('user_name').send_keys(self.user.user_name)
        b.find_element_by_name('password').send_keys(self.password)
        b.find_element_by_name('login').click()
        # Did it work?
        b.find_element_by_xpath('//title[text()="My Jobs"]')

    def test_login_link_escapes_uri_characters(self):
        bad_group_name = u'!@#$%^&*()_+{}|:><?'
        with session.begin():
            group = data_setup.create_group(group_name=bad_group_name)

        # Go to the group page, whose URL contains URI-delimiting characters
        b = self.browser
        b.get(get_server_base() + '/groups/%s' % urllib.parse.quote(bad_group_name))

        # Click log in, and fill in details
        b.find_element_by_link_text('Log in').click()
        b.find_element_by_name('user_name').send_keys(self.user.user_name)
        b.find_element_by_name('password').send_keys(self.password)
        b.find_element_by_name('login').click()

        # We should be back at the group page
        b.find_element_by_xpath('//title[text()="%s"]' % bad_group_name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=674566

    def test_message_when_not_logged_in(self):
        b = self.browser
        b.get(get_server_base() + 'jobs/mine')
        # XXX should check for 403 response code
        self.assertEqual(b.find_element_by_css_selector('#message').text,
                          'Please log in.')

    def test_message_when_explicitly_logging_in(self):
        b = self.browser
        b.get(get_server_base())
        b.find_element_by_link_text('Log in').click()
        self.assertEqual(b.find_element_by_css_selector('#message').text,
                          'Please log in.')

    def test_message_when_password_mistyped(self):
        b = self.browser
        login(b, self.user.user_name, 'not the right password')
        self.assertEqual(b.find_element_by_css_selector('#message').text,
                          'The credentials you supplied were not correct or '
                          'did not grant access to this resource.')

    def test_disabled_accounts_cannot_log_in(self):
        with session.begin():
            self.user.disabled = True
        b = self.browser
        login(b, self.user.user_name, self.password)
        self.assertEqual(b.find_element_by_css_selector('#message').text,
                          'The credentials you supplied were not correct or '
                          'did not grant access to this resource.')

    def post_login_form(self, **data):
        return requests.post(get_server_base() + 'login',
                             data=dict(user_name=self.user.user_name, **data),
                             allow_redirects=False)

    def test_status_codes(self):
        self.assertEqual(requests.get(get_server_base() + 'login').status_code, 403)
        self.assertEqual(self.post_login_form(password='wrong').status_code, 403)
        self.assertEqual(self.post_login_form(password='').status_code, 403)
        self.assertEqual(self.post_login_form().status_code, 403)
        response = requests.get(get_server_base() + 'forbidden?reason=<b>no</b>')
        self.assertEqual(response.status_code, 403)
        self.assertIn('&lt;b&gt;no&lt;/b&gt;', response.text)

    def test_only_redirects_to_beaker(self):
        for forward_url, expected in [('/jobs/mine?q=id:1', 'jobs/mine?q=id:1'),
                                      ('//example.com/', ''),
                                      ('/\\example.com/', ''),
                                      ('http://example.com/', '')]:
            response = self.post_login_form(password=self.password,
                                            forward_url=forward_url)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers['Location'], get_server_base() + expected)

    def test_logout(self):
        b = self.browser
        login(b, self.user.user_name, self.password)
        b.get(get_server_base() + 'logout')
        b.find_element_by_link_text('Log in')
        self.assertEqual('Systems', b.title)
        b.get(get_server_base() + 'jobs/mine')
        b.find_element_by_name('user_name')
