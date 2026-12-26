
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from hashlib import sha1
import requests
from bkr.common.helpers import ensure_text
from bkr.server.database import session
from bkr.server.model import User
from bkr.inttest import data_setup, DatabaseTestCase
from bkr.inttest.server.requests_utils import login as requests_login


class LoginHTTPTest(DatabaseTestCase):
    password = u'password'

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password=self.password)

    # https://bugzilla.redhat.com/show_bug.cgi?id=994751
    def test_old_password_hashes_are_migrated(self):
        with session.begin():
            # unsalted SHA1 is the old hash format from TurboGears 1.0
            self.user._password = ensure_text(
                    sha1(self.password.encode('utf8')).hexdigest())
        requests_login(requests.Session(), self.user.user_name, self.password)
        with session.begin():
            session.refresh(self.user)
            self.assertTrue(self.user._password.startswith('$pbkdf2-sha512$'),
                         self.user._password)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1095010
    def test_ldap_login_with_existing_email_address(self):
        # Logging in with an LDAP account would fail when there was another
        # existing account with the same e-mail address, since Beaker's
        # database schema was enforcing uniqueness.
        # 'bz1095010_user' is defined in bkr/inttest/ldap-data.ldif
        # with this e-mail address:
        email = u'bz1095010@example.invalid'
        with session.begin():
            data_setup.create_user(user_name=u'bz1095010_other',
                                   email_address=email)
        requests_login(requests.Session(), u'bz1095010_user', u'password')
        with session.begin():
            newly_created_user = User.by_user_name(u'bz1095010_user')
            self.assertTrue(newly_created_user is not None,
                         'bz1095010_user should have been created from LDAP')
